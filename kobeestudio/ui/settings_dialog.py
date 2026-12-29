"""Application settings, profile/default, and SVG upload management UI."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, Optional
import io
import zipfile
import threading

import wx

from ..core.app_preferences import AppPreferences, AppPreferencesStore
from ..core.measurement_units import MeasurementUnit, from_millimetres, to_millimetres
from ..core.quick_labels import QuickLabelStore
from ..core.settings_profiles import SettingsProfileStore
from ..core.svg_symbols import SvgAssetStore, render_svg
from ..core.library_archive import export_library, reset_library, restore_library
from ..core.data_health import backup_data_issues, scan_user_data
from ..core.font_library import (
    PCB_SYMBOL_GLYPHS,
    FontLibraryStore,
    catalog_family_likely_supports_symbols,
    missing_font_glyphs,
)
from ..core.component_presets import ComponentPresetStore
from ..core.project_data import ProjectDataCatalogStore
from ..core.raster_trace import RasterTraceSettings, trace_png_file
from ..version import __version__
from .theme import apply_native_theme, design_colours, ui_font
from .async_dialog import AsyncDialog
from .dialogs import TextPrompt, TickPrompt, message_box
from .themed_controls import (
    FieldFlow,
    FieldFocusScroll,
    Hairline,
    KobeeTab,
    SurfacePanel,
    ThemedActionButton,
    ThemedCheckBox,
    ThemedChoice,
    ThemedComboField,
    ThemedListBox,
    ThemedSpinCtrl,
    ThemedSpinCtrlDouble,
    ThemedTextField,
    add_dialog_footer,
    buffered_paint_dc,
    draw_grid,
    draw_mark,
    set_wrapped_label,
    styled_text,
)
from .project_data_ui import ProjectDataSettingsPage


MODULE_LABELS = {
    "labels": "Labels",
    "pin_headers": "Header overlays",
    "component_callouts": "Component callouts",
    "component_arrays": "Component arrays",
    "machine_codes": "QR codes and barcodes",
    "graphics": "Imported graphics",
    "board_tools": "Board tools",
}
MODULE_BY_LABEL = {label: module for module, label in MODULE_LABELS.items()}
SYMBOL_CATEGORIES = ("Custom", "Controls", "Direction", "Electrical", "PCB", "Safety")
SYMBOL_VARIANTS = ("default", "rounded")
PAGE_MARGIN = 24


class FontPreviewPanel(wx.Panel):
    """Small cached-polygon canvas used by the on-demand font browser."""

    def __init__(self, parent):
        super().__init__(parent, style=wx.BORDER_NONE)
        self.SetMinSize(wx.Size(-1, 86))
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self._filled = ()
        self._strokes = ()
        self._message = "Select a font family to preview it"
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_SIZE, lambda event: (self.Refresh(False), event.Skip()))

    def AcceptsFocus(self):
        return False  # only a picture, so Tab skips it

    def AcceptsFocusFromKeyboard(self):
        return False

    def set_message(self, message):
        self._filled = (); self._strokes = (); self._message = str(message)
        self.Refresh(False)

    def set_artwork(self, artwork):
        self._filled = tuple(artwork.filled_polygons)
        self._strokes = tuple(artwork.strokes)
        self._message = ""
        self.Refresh(False)

    def set_polygons(self, polygons):
        """Show generic SVG polygons as an asset-library preview."""
        self._filled = tuple(polygons)
        self._strokes = ()
        self._message = ""
        self.Refresh(False)

    def _on_paint(self, event):
        dc = buffered_paint_dc(self)
        colours = design_colours(wx)
        foreground = colours["on_board"]
        dc.SetBackground(wx.Brush(colours["board"])); dc.Clear()
        grid = getattr(self.GetParent(), "grid_colour", None)
        draw_grid(dc, self.GetClientSize(), colours["board_grid"], self.GetPosition() if grid else (0, 0))
        rect = self.GetClientRect().Deflate(14)
        polygons = self._filled + tuple(stroke.points for stroke in self._strokes)
        points = tuple(point for polygon in polygons for point in polygon)
        if not points:
            dc.SetFont(ui_font(wx))
            dc.SetTextForeground(foreground)
            dc.DrawLabel(self._message, rect, wx.ALIGN_CENTER)
            return
        min_x = min(point.x for point in points); max_x = max(point.x for point in points)
        min_y = min(point.y for point in points); max_y = max(point.y for point in points)
        width = max(0.001, max_x - min_x); height = max(0.001, max_y - min_y)
        scale = min(rect.width / width, rect.height / height) * 0.88
        centre_x = (min_x + max_x) / 2.0; centre_y = (min_y + max_y) / 2.0

        def device(point):
            return wx.Point(
                round(rect.GetX() + rect.width / 2.0 + (point.x - centre_x) * scale),
                round(rect.GetY() + rect.height / 2.0 + (point.y - centre_y) * scale),
            )

        dc.SetPen(wx.Pen(foreground, 1)); dc.SetBrush(wx.Brush(foreground))
        for polygon in self._filled:
            if len(polygon) >= 3:
                dc.DrawPolygon(tuple(device(point) for point in polygon))
        dc.SetBrush(wx.TRANSPARENT_BRUSH)
        for stroke in self._strokes:
            if len(stroke.points) >= 2:
                dc.SetPen(wx.Pen(foreground, max(1, round(stroke.width_mm * scale))))
                dc.DrawLines(tuple(device(point) for point in stroke.points))


class SettingsPage(FieldFocusScroll, wx.ScrolledWindow):
    """Keep every settings action reachable on compact laptop displays."""

    def __init__(self, parent):
        super().__init__(parent, style=wx.VSCROLL | wx.TAB_TRAVERSAL)
        self.SetScrollRate(0, 12)
        self._notes = []
        self.Bind(wx.EVT_SIZE, self._on_size)

    def note(self, text, colour="muted"):
        """Add guidance that wraps again whenever the page changes width."""
        control = styled_text(self, text, colour)
        self._notes.append((control, text))
        return control

    def fit(self):
        width = self.GetClientSize().width
        for control, text in self._notes:
            # A comfortable line length matters more than filling a wide page.
            set_wrapped_label(control, text, max(180, min(660, width - 2 * PAGE_MARGIN)))
        self.Layout()
        self.FitInside()

    def _on_size(self, event):
        self.fit()
        event.Skip()


class StatusText(wx.StaticText):
    """One line of status on the board; the tooltip keeps a long message whole."""

    def __init__(self, parent, label):
        super().__init__(parent, style=wx.ST_ELLIPSIZE_END | wx.ST_NO_AUTORESIZE)
        self.SetFont(ui_font(wx, 0.93))
        self.SetForegroundColour(design_colours(wx)["on_board"])
        self.keep_colour = True
        self.SetLabel(label)

    def SetLabel(self, label):
        super().SetLabel(label)
        self.SetToolTip(label)


class SettingsSidebar(SurfacePanel):
    """The column of pages at the left of Settings."""

    def __init__(self, parent):
        super().__init__(parent, grid="grid", right=True)
        self.SetMinSize(wx.Size(184, -1))

    def paint_content(self, dc, colours):
        draw_mark(dc, 26, 20, 22, colours["accent"])
        dc.SetFont(ui_font(wx, 1.35, "medium"))
        dc.SetTextForeground(colours["text"])
        dc.DrawText("Settings", 58, 31 - dc.GetTextExtent("Settings").height // 2)


def _labelled(dialog, label):
    return styled_text(dialog, label, "muted", 0.93)


def _finish_form(dialog, root, accept_label):
    """Add the shared footer and give a small form dialog its colours."""
    button = add_dialog_footer(dialog, root, accept_label)
    colours = design_colours(wx)
    dialog.SetBackgroundColour(colours["panel"])
    apply_native_theme(dialog, wx, {**colours, "surface": colours["panel"], "active": colours["field"]})
    return button


class SymbolUploadDetailsDialog(wx.Dialog):
    """Collect friendly symbol metadata; filenames are never user-facing IDs."""

    def __init__(self, parent, *, title, name, category="Custom", variant="default", existing_family=False):
        super().__init__(parent, title=title, style=wx.DEFAULT_DIALOG_STYLE)
        root = wx.BoxSizer(wx.VERTICAL)
        grid = FieldFlow()
        root.Add(grid, 0, wx.EXPAND | wx.ALL, 20)
        self.name_ctrl = ThemedTextField(self, value=name)
        self.name_ctrl.Enable(not existing_family)
        grid.add_field(_labelled(self, "Display name"), self.name_ctrl, wide=True)
        self.category_ctrl = ThemedComboField(self, value=category, choices=SYMBOL_CATEGORIES)
        self.category_ctrl.Enable(not existing_family)
        grid.add_field(_labelled(self, "Category"), self.category_ctrl)
        self.variant_ctrl = ThemedChoice(self, choices=SYMBOL_VARIANTS)
        self.variant_ctrl.SetStringSelection(variant)
        grid.add_field(_labelled(self, "Variant"), self.variant_ctrl)
        note = styled_text(self, "Use default for the primary symbol. Add the rounded variant to the same family when it has a meaningful rounded design.", "muted", 0.93)
        note.Wrap(400)
        root.Add(note, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 20)
        root.SetMinSize(wx.Size(440, -1))
        _finish_form(self, root, "Save")
        self.SetSizerAndFit(root)

    def values(self):
        return self.name_ctrl.GetValue(), self.category_ctrl.GetValue(), self.variant_ctrl.GetStringSelection()


class QuickLabelDetailsDialog(wx.Dialog):
    """Create or edit a user quick label without exposing implementation IDs."""

    def __init__(self, parent, catalog, *, label=None):
        super().__init__(parent, title="Edit quick label" if label else "Add quick label", style=wx.DEFAULT_DIALOG_STYLE)
        root = wx.BoxSizer(wx.VERTICAL)
        grid = FieldFlow()
        root.Add(grid, 0, wx.EXPAND | wx.ALL, 20)
        self.text_ctrl = ThemedTextField(self, value=label.text if label else "")
        grid.add_field(_labelled(self, "Label text"), self.text_ctrl, wide=True)
        self.category_ctrl = ThemedTextField(self, value=label.category if label else "Custom")
        grid.add_field(_labelled(self, "Category"), self.category_ctrl)
        self._symbol_refs = [""] + ["{}@@{}".format(item.asset_id, item.variant) for item in catalog.symbols]
        symbol_choices = ["No symbol"] + [
            "{}{}".format(item.name, " — " + item.variant.replace("_", " ").title() if item.variant != "default" else "")
            for item in catalog.symbols
        ]
        self.symbol_choice = ThemedChoice(self, choices=symbol_choices)
        existing_ref = "{}@@{}".format(label.symbol_id, label.symbol_variant) if label and label.symbol_id else ""
        self.symbol_choice.SetSelection(self._symbol_refs.index(existing_ref) if existing_ref in self._symbol_refs else 0)
        grid.add_field(_labelled(self, "Linked symbol"), self.symbol_choice, wide=True)
        note = styled_text(self, "Labels can be project-only or stored in your portable library. Bundled labels remain read-only.", "muted", 0.93)
        note.Wrap(400)
        root.Add(note, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 20)
        root.SetMinSize(wx.Size(440, -1))
        _finish_form(self, root, "Save")
        self.SetSizerAndFit(root)

    def values(self):
        reference = self._symbol_refs[max(0, self.symbol_choice.GetSelection())]
        if not reference:
            return self.text_ctrl.GetValue(), self.category_ctrl.GetValue(), "", "default"
        symbol_id, variant = reference.split("@@", 1)
        return self.text_ctrl.GetValue(), self.category_ctrl.GetValue(), symbol_id, variant


class ComponentPresetDetailsDialog(wx.Dialog):
    """Create or edit a preset in ``unit``; the values returned are always millimetres."""

    def __init__(self, parent, preset=None, unit=MeasurementUnit.MILLIMETRES):
        super().__init__(parent, title="Edit component preset" if preset else "Add component preset")
        root = wx.BoxSizer(wx.VERTICAL)
        grid = FieldFlow()
        root.Add(grid, 0, wx.EXPAND | wx.ALL, 20)
        values = {
            "name": preset.name if preset else "Custom component",
            "width": preset.width_mm if preset else 5.0,
            "height": preset.height_mm if preset else 5.0,
            "radius": preset.cutout_radius_mm if preset else 0.2,
        }
        self.name = ThemedTextField(self, value=values["name"])
        self._unit = unit
        self._initial = {}

        def size(key, minimum, increment):
            shown = from_millimetres(values[key], unit)
            control = ThemedSpinCtrlDouble(
                self, min=from_millimetres(minimum, unit), max=from_millimetres(1000, unit),
                initial=shown, inc=increment if unit is MeasurementUnit.MILLIMETRES else 1,
            )
            # An untouched field keeps its exact size instead of a rounded one.
            self._initial[control] = (control.GetValue(), values[key])
            return control

        self.width = size("width", 0.1, 0.1)
        self.height = size("height", 0.1, 0.1)
        self.shape = ThemedChoice(self, choices=("Rectangle", "Rounded rectangle", "Pill", "Tactile switch"))
        shape_id = preset.cutout_shape if preset else "rounded_rectangle"
        self.shape.SetStringSelection({"rectangle":"Rectangle", "rounded_rectangle":"Rounded rectangle", "pill":"Pill", "tactile_switch":"Tactile switch"}[shape_id])
        self.radius = size("radius", 0, 0.05)
        for label, control in (("Name", self.name), ("Width ({})".format(unit.value), self.width), ("Height ({})".format(unit.value), self.height), ("Cutout", self.shape), ("Radius ({})".format(unit.value), self.radius)):
            grid.add_field(_labelled(self, label), control, wide=label == "Name")
        root.SetMinSize(wx.Size(440, -1))
        _finish_form(self, root, "Save")
        self.SetSizerAndFit(root)

    def values(self):
        shape = {"Rectangle":"rectangle", "Rounded rectangle":"rounded_rectangle", "Pill":"pill", "Tactile switch":"tactile_switch"}[self.shape.GetStringSelection()]
        return (
            self.name.GetValue(), self._millimetres(self.width), self._millimetres(self.height), shape,
            self._millimetres(self.radius),
        )

    def _millimetres(self, control):
        shown, original = self._initial[control]
        return original if control.GetValue() == shown else to_millimetres(control.GetValue(), self._unit)


class PngTraceDialog(AsyncDialog):
    """Interactive, bounded PNG trace controls with a live monochrome preview."""
    def __init__(self, parent, source: Path, settings: RasterTraceSettings = None):
        super().__init__(parent, title="Convert PNG to PCB graphic", style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.source = Path(source); self.result = None; settings = settings or RasterTraceSettings()
        # Keep the controls in a real, bounded column.  A raw sizer used as a
        # direct dialog child lets the sliders claim all horizontal space on
        # Cocoa, leaving the bitmap at zero width.
        outer = wx.BoxSizer(wx.VERTICAL)
        root = wx.BoxSizer(wx.HORIZONTAL)
        outer.Add(root, 1, wx.EXPAND)
        controls_panel = wx.Panel(self)
        controls_panel.SetBackgroundColour(design_colours(wx)["panel"])
        controls_panel.SetMinSize(wx.Size(340, -1))
        controls = wx.BoxSizer(wx.VERTICAL)
        controls_panel.SetSizer(controls)
        controls.Add(styled_text(controls_panel, "Convert PNG", scale=1.6, weight="medium"), 0, wx.BOTTOM, 12)
        grid = FieldFlow(); controls.Add(grid, 0, wx.EXPAND)
        self.threshold = wx.Slider(controls_panel, minValue=0, maxValue=255, value=settings.threshold)
        self.alpha = wx.Slider(controls_panel, minValue=0, maxValue=255, value=settings.alpha_cutoff)
        for slider in (self.threshold, self.alpha):
            # Cocoa reports a height smaller than the slider's round handle.
            slider.SetMinSize(wx.Size(-1, max(28, slider.GetBestSize().height)))
        self.smoothing = ThemedSpinCtrl(controls_panel, min=0, max=3, initial=settings.smoothing)
        self.despeckle = ThemedSpinCtrl(controls_panel, min=0, max=10000, initial=settings.despeckle_pixels)
        self.width = ThemedSpinCtrlDouble(controls_panel, min=0.1, max=1000, initial=settings.width_mm, inc=0.1)
        self.invert = ThemedCheckBox(controls_panel, label="Use light pixels as printable artwork", value=settings.invert)
        self.crop = ThemedCheckBox(controls_panel, label="Crop transparent/empty edges", value=settings.auto_crop)
        for label, control in (("Threshold",self.threshold),("Alpha cutoff",self.alpha),("Smoothing",self.smoothing),("Despeckle pixels",self.despeckle),("Output width (mm)",self.width)):
            grid.add_field(_labelled(controls_panel, label), control, wide=isinstance(control, wx.Slider))
        controls.Add(self.invert,0,wx.TOP,10); controls.Add(self.crop,0,wx.TOP,7)
        self.legend = _labelled(controls_panel, "")
        controls.Add(self.legend, 0, wx.EXPAND | wx.TOP, 10)
        self.status = styled_text(controls_panel, ""); controls.Add(self.status,0,wx.EXPAND|wx.TOP,10)
        # The traced picture sits on the board colour, like the main preview.
        preview_panel = SurfacePanel(self, "board", grid="board_grid")
        preview_sizer = wx.BoxSizer(wx.VERTICAL)
        self.preview = wx.StaticBitmap(preview_panel)
        self.preview.SetMinSize(wx.Size(380, 380))
        preview_sizer.Add(self.preview, 1, wx.EXPAND | wx.ALL, 20)
        preview_panel.SetSizer(preview_sizer)
        root.Add(controls_panel, 0, wx.EXPAND | wx.ALL, 20)
        root.Add(preview_panel, 1, wx.EXPAND)
        self.accept_button = _finish_form(self, outer, "Use graphic")
        self.SetSizer(outer); self.SetMinSize(wx.Size(820, 540)); self.SetSize(wx.Size(960, 600))
        self._preview_generation = 0; self._preview_timer = self.own_timer()
        self.Bind(wx.EVT_TIMER, self._start_preview, self._preview_timer)
        self._preview_resize_timer = self.own_timer()
        self.Bind(wx.EVT_TIMER, self._refresh_preview_bitmap, self._preview_resize_timer)
        self.preview.Bind(wx.EVT_SIZE, self._on_preview_size)
        for control in (self.threshold,self.alpha,self.smoothing,self.despeckle,self.width,self.invert,self.crop):
            event_types = (
                (wx.EVT_SLIDER,) if isinstance(control, wx.Slider)
                else (wx.EVT_CHECKBOX,) if isinstance(control, ThemedCheckBox)
                else (wx.EVT_TEXT, wx.EVT_SPINCTRL, wx.EVT_SPINCTRLDOUBLE)
            )
            for event_type in event_types:
                control.Bind(event_type, self._changed)
        self._queue_preview()
        # Controls are taller on some systems. Without this the last line is cut.
        needed = self.ClientToWindowSize(outer.CalcMin()).height
        self.SetMinSize(wx.Size(820, max(540, needed))); self.SetSize(wx.Size(960, max(600, needed)))

    def settings(self):
        return RasterTraceSettings(self.threshold.GetValue(), self.invert.GetValue(), self.alpha.GetValue(), self.crop.GetValue(), self.smoothing.GetValue(), self.despeckle.GetValue(), self.width.GetValue())

    def _changed(self,event): self._queue_preview(); event.Skip()
    def _queue_preview(self):
        if not self.accepts_background_results():
            return
        self._preview_generation += 1; self.result = None
        self.accept_button.Disable()
        printable = "light source pixels" if self.invert.GetValue() else "dark source pixels"
        set_wrapped_label(
            self.legend,
            "Preview key: black = printable PCB artwork; white = relief (nothing is placed). "
            "This trace currently uses {}.".format(printable),
            330,
        )
        self.legend.GetParent().Layout()
        self.status.SetLabel("Tracing preview…")
        self._preview_timer.StartOnce(120)

    def _start_preview(self, event=None):
        if not self.accepts_background_results():
            return
        generation=self._preview_generation; settings=self.settings(); source=self.source
        def worker():
            try: result,error=trace_png_file(source,settings),None
            except Exception as caught: result,error=None,caught
            wx.CallAfter(self._finish_preview,generation,result,error)
        threading.Thread(target=worker,daemon=True).start()

    def _finish_preview(self, generation, result, error):
        if not self.accepts_background_results() or generation != self._preview_generation: return
        if error is not None:
            self.result=None; self.status.SetLabel(str(error))
            self.accept_button.Disable()
            return
        self.result=result
        try:
            self._refresh_preview_bitmap()
            self.status.SetLabel("{} × {} traced pixels".format(*self.result.pixel_size))
            self.accept_button.Enable()
        except Exception as caught:
            self.result=None; self.status.SetLabel(str(caught))
            self.accept_button.Disable()

    def _on_preview_size(self, event):
        if self.accepts_background_results() and self.result is not None:
            self._preview_resize_timer.StartOnce(60)
        event.Skip()

    def _refresh_preview_bitmap(self, event=None):
        if not self.accepts_background_results() or self.result is None:
            return
        image = wx.Image(io.BytesIO(self.result.preview_png), wx.BITMAP_TYPE_PNG)
        target = self.preview.GetClientSize()
        scale = min(
            max(1, target.width) / image.GetWidth(),
            max(1, target.height) / image.GetHeight(),
        )
        image = image.Scale(
            max(1, int(image.GetWidth() * scale)),
            max(1, int(image.GetHeight() * scale)),
            wx.IMAGE_QUALITY_HIGH,
        )
        self.preview.SetBitmap(wx.Bitmap(image))


class SettingsDialog(AsyncDialog):
    """Manage preferences and user data without coupling it to editor layout."""

    def __init__(
        self,
        parent,
        *,
        preferences_store: AppPreferencesStore,
        profile_store: SettingsProfileStore,
        global_asset_store: SvgAssetStore,
        project_asset_store: Optional[SvgAssetStore],
        global_label_store: QuickLabelStore,
        project_label_store: Optional[QuickLabelStore],
        symbol_catalog,
        hidden_symbol_ids=(),
        hidden_label_ids=(),
        current_module: str,
        preferences_changed: Callable[[AppPreferences], None],
        font_store: Optional[FontLibraryStore] = None,
        global_component_store: Optional[ComponentPresetStore] = None,
        project_component_store: Optional[ComponentPresetStore] = None,
        font_preview_renderer: Optional[Callable] = None,
        project_data_catalog_store: Optional[ProjectDataCatalogStore] = None,
        system_font_names=(),
        system_font_paths=None,
        initial_page: int = 0,
    ):
        # Display scaling leaves less room, and the buttons at the bottom must
        # not end up behind the taskbar.
        display = wx.GetClientDisplayRect()
        super().__init__(
            parent,
            title="Kobee Studio Settings",
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
            size=wx.Size(min(980, display.width - 50), min(700, display.height - 50)),
        )
        self.preferences_store = preferences_store
        self.profile_store = profile_store
        self.global_asset_store = global_asset_store
        self.project_asset_store = project_asset_store
        self.global_label_store = global_label_store
        self.project_label_store = project_label_store
        self.font_store = font_store or FontLibraryStore(preferences_store.root)
        self.global_component_store = global_component_store or ComponentPresetStore.global_store(preferences_store.root)
        self.project_component_store = project_component_store
        self.font_preview_renderer = font_preview_renderer
        self.project_data_catalog_store = project_data_catalog_store or ProjectDataCatalogStore(preferences_store.root)
        self.symbol_catalog = symbol_catalog
        self._hidden_symbol_ids = set(hidden_symbol_ids)
        self._hidden_label_ids = set(hidden_label_ids)
        self.current_module = current_module
        self.preferences_changed = preferences_changed
        self._saved_preferences = self.preferences_store.load()
        self._favourite_font_names = set(self._saved_preferences.favourite_font_names)
        self._enabled_system_font_names = set(self._saved_preferences.enabled_system_font_names)
        self._system_font_names = tuple(sorted({str(name) for name in system_font_names if str(name).strip()}, key=str.casefold))
        self._system_font_paths = {
            str(name): Path(path)
            for name, path in dict(system_font_paths or {}).items()
            if str(name).strip() and str(path).strip()
        }
        self._profiles = ()
        self._upload_items = ()
        self._quick_labels = ()
        self.restart_editor = False
        self._font_preview_generation = 0
        self._font_preview_loading = False
        self._font_preview_timer = self.own_timer()
        self.Bind(wx.EVT_TIMER, self._on_font_preview_timer, self._font_preview_timer)

        root = wx.BoxSizer(wx.VERTICAL)
        body = wx.BoxSizer(wx.HORIZONTAL)
        root.Add(body, 1, wx.EXPAND)
        self.sidebar = SettingsSidebar(self)
        body.Add(self.sidebar, 0, wx.EXPAND)
        self.notebook = wx.Simplebook(self)
        body.Add(self.notebook, 1, wx.EXPAND)
        self.general_page = SettingsPage(self.notebook)
        self.profile_page = SettingsPage(self.notebook)
        self.fonts_page = SettingsPage(self.notebook)
        self.assets_page = wx.Panel(self.notebook)
        self.components_page = SettingsPage(self.notebook)
        try:
            self.project_data_page = ProjectDataSettingsPage(self.notebook, self.project_data_catalog_store)
        except Exception as error:
            # Settings must remain available even if an optional catalog page
            # encounters damaged user data or a platform-specific wx issue.
            self.project_data_page = wx.Panel(self.notebook)
            fallback = wx.BoxSizer(wx.VERTICAL)
            fallback.Add(wx.StaticText(self.project_data_page, label="Project Data settings are temporarily unavailable."), 0, wx.ALL, 14)
            detail = wx.StaticText(self.project_data_page, label="Open Data & backup → Data health after Settings opens, then make a recovery copy before repairing the affected record.\n\n{}".format(error))
            detail.Wrap(620)
            fallback.Add(detail, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 14)
            self.project_data_page.SetSizer(fallback)
        self.asset_book = wx.Simplebook(self.assets_page)
        self.upload_page = SettingsPage(self.asset_book)
        self.quick_labels_page = SettingsPage(self.asset_book)
        self.library_page = wx.Panel(self.notebook)
        self.library_book = wx.Simplebook(self.library_page)
        self.library_backup_page = SettingsPage(self.library_book)
        self.library_visibility_page = SettingsPage(self.library_book)
        self.library_health_page = SettingsPage(self.library_book)
        self.info_page = SettingsPage(self.notebook)
        self.asset_book.AddPage(self.upload_page, "")
        self.asset_book.AddPage(self.quick_labels_page, "")
        asset_root = wx.BoxSizer(wx.VERTICAL)
        asset_tabs = wx.BoxSizer(wx.HORIZONTAL)
        self._asset_page_buttons = []
        for index, label in enumerate(("Icons & graphics", "Quick labels")):
            button = KobeeTab(self.assets_page, label, lambda page=index: self._select_asset_page(page), kind="sub")
            self._asset_page_buttons.append(button)
            asset_tabs.Add(button, 0)
        asset_root.Add(asset_tabs, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN - KobeeTab.GAPS["sub"])
        asset_root.Add(self._line(self.assets_page), 0, wx.EXPAND)
        asset_root.Add(self.asset_book, 1, wx.EXPAND)
        self.assets_page.SetSizer(asset_root)
        for page in (self.library_backup_page, self.library_visibility_page, self.library_health_page):
            self.library_book.AddPage(page, "")
        library_root = wx.BoxSizer(wx.VERTICAL)
        library_tabs = wx.BoxSizer(wx.HORIZONTAL)
        self._library_page_buttons = []
        for index, label in enumerate(("Backup & reset", "Bundled visibility", "Data health")):
            button = KobeeTab(self.library_page, label, lambda page=index: self._select_library_page(page), kind="sub")
            self._library_page_buttons.append(button)
            library_tabs.Add(button, 0)
        library_root.Add(library_tabs, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN - KobeeTab.GAPS["sub"])
        library_root.Add(self._line(self.library_page), 0, wx.EXPAND)
        library_root.Add(self.library_book, 1, wx.EXPAND)
        self.library_page.SetSizer(library_root)
        for page in (self.general_page, self.profile_page, self.fonts_page, self.assets_page, self.components_page, self.project_data_page, self.library_page, self.info_page):
            self.notebook.AddPage(page, "")
        self._page_buttons = []
        page_tabs = wx.BoxSizer(wx.VERTICAL)
        page_tabs.AddSpacer(64)
        for index, label in enumerate(("General", "Profiles", "Fonts", "Asset library", "Component presets", "Project Data", "Data & backup", "About")):
            button = KobeeTab(self.sidebar, label, lambda page=index: self._select_page(page), kind="side")
            self._page_buttons.append(button)
            page_tabs.Add(button, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 0)
            page_tabs.AddSpacer(4)
        inset = wx.BoxSizer(wx.HORIZONTAL)
        inset.Add(page_tabs, 1, wx.LEFT | wx.RIGHT, 14)
        self.sidebar.SetSizer(inset)
        add_dialog_footer(self, root, "Save settings", self._on_ok)
        self.SetSizer(root)
        # The whole side menu and the footer must fit. Linux counts the title
        # bar in the window's size, hence the extra room.
        menu_height = self.sidebar.GetBestSize().height + 62 + 40
        self.SetMinSize(wx.Size(620, max(460, menu_height)))

        self._build_general_page()
        self._build_profile_page()
        self._build_fonts_page()
        self._build_upload_page()
        self._build_quick_labels_page()
        self._build_components_page()
        self._build_library_page()
        self._apply_theme()
        self._select_page(max(0, min(int(initial_page), len(self._page_buttons) - 1)))
        self._select_asset_page(0)
        self._select_library_page(0)

    def _select_page(self, index):
        self.notebook.ChangeSelection(index)
        page = self.notebook.GetCurrentPage()
        if isinstance(page, SettingsPage):
            page.fit()
        else:
            page.Layout()
        for button_index, button in enumerate(self._page_buttons):
            button.set_active(button_index == index)

    def _select_asset_page(self, index):
        self.asset_book.ChangeSelection(index)
        page = self.asset_book.GetCurrentPage()
        page.fit()
        for button_index, button in enumerate(self._asset_page_buttons):
            button.set_active(button_index == index)

    def _select_library_page(self, index):
        self.library_book.ChangeSelection(index)
        page = self.library_book.GetCurrentPage()
        page.fit()
        for button_index, button in enumerate(self._library_page_buttons):
            button.set_active(button_index == index)

    def _apply_theme(self):
        colours = design_colours(wx)
        palette = {**colours, "surface": colours["panel"], "active": colours["field"]}
        self.SetBackgroundColour(palette["window"])
        self.notebook.SetBackgroundColour(palette["surface"])
        for page in (self.general_page, self.profile_page, self.fonts_page, self.assets_page, self.upload_page, self.quick_labels_page, self.components_page, self.library_page, self.library_backup_page, self.library_visibility_page, self.library_health_page, self.info_page):
            page.SetBackgroundColour(palette["surface"])
        apply_native_theme(self, wx, palette)
        for control in (getattr(self, "profile_list", None), getattr(self, "available_font_list", None), getattr(self, "activated_font_list", None), getattr(self, "component_list", None), getattr(self, "upload_list", None), getattr(self, "quick_label_list", None), getattr(self, "visibility_list", None), getattr(self, "data_health_list", None)):
            if control is None:
                continue
            try:
                control.SetOwnBackgroundColour(palette["active"])
                control.SetBackgroundColour(palette["active"])
                control.SetOwnForegroundColour(palette["text"])
                control.SetForegroundColour(palette["text"])
            except AttributeError:
                pass

    @staticmethod
    def _heading(parent, text):
        return styled_text(parent, text, scale=1.9, weight="medium")

    @staticmethod
    def _section(parent, text):
        return styled_text(parent, text, scale=1.2, weight="medium")

    @staticmethod
    def _line(parent):
        return Hairline(parent)

    def _build_general_page(self):
        root = wx.BoxSizer(wx.VERTICAL)
        self.general_page.SetSizer(root)
        root.AddSpacer(20)
        root.Add(self._heading(self.general_page, "Application preferences"), 0, wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        root.AddSpacer(8)
        helper = self.general_page.note("Appearance applies when the editor is next opened. Dimensions remain stored in millimetres.")
        root.Add(helper, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        grid = FieldFlow()
        root.Add(grid, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN)

        preferences = self.preferences_store.load()
        self.appearance_choice = ThemedChoice(
            self.general_page,
            choices=("Follow system", "Light", "Dark"),
        )
        self.appearance_choice.SetStringSelection(
            {"system": "Follow system", "light": "Light", "dark": "Dark"}[preferences.appearance]
        )
        grid.add_field(_labelled(self.general_page, "Appearance"), self.appearance_choice)

        self.unit_choice = ThemedChoice(self.general_page, choices=("Millimetres (mm)", "Mils (mil)"))
        self.unit_choice.SetStringSelection(
            "Mils (mil)" if preferences.measurement_unit is MeasurementUnit.MILS else "Millimetres (mm)"
        )
        self.unit_choice.Bind(wx.EVT_CHOICE, lambda event: self._refresh_components())
        grid.add_field(_labelled(self.general_page, "Measurement display"), self.unit_choice)

    def _build_profile_page(self):
        root = wx.BoxSizer(wx.VERTICAL)
        self.profile_page.SetSizer(root)
        root.AddSpacer(20)
        root.Add(self._heading(self.profile_page, "Saved profiles"), 0, wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        root.AddSpacer(8)
        self.module_choice = ThemedChoice(self.profile_page, choices=tuple(MODULE_BY_LABEL))
        self.module_choice.SetStringSelection(MODULE_LABELS.get(self.current_module, "Labels"))
        self.module_choice.Bind(wx.EVT_CHOICE, self._on_profile_module_changed)
        fields = FieldFlow(); fields.add_field(_labelled(self.profile_page, "Module"), self.module_choice, wide=True)
        root.Add(fields, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN); root.AddSpacer(13)

        self.profile_list = ThemedListBox(self.profile_page)
        root.Add(self.profile_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        actions = wx.WrapSizer(wx.HORIZONTAL, flags=0)
        for label, handler in (
            ("Set default", self._set_default_profile),
            ("Clear default", self._clear_default_profile),
            ("Delete", self._delete_profile),
        ):
            button = ThemedActionButton(self.profile_page, label, lambda handler=handler: handler(None))
            actions.Add(button, 0, wx.RIGHT, 6)
        root.Add(actions, 0, wx.ALL, PAGE_MARGIN)
        note = self.profile_page.note(
            "Save and recall profiles from each editor tool. Set one default here to use it for new artwork; without one, the app’s standard defaults are used.",
        )
        root.Add(note, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        self._refresh_profiles()

    def _profile_module(self) -> str:
        return MODULE_BY_LABEL[self.module_choice.GetStringSelection()]

    def _selected_profile(self):
        selection = self.profile_list.GetSelection()
        return self._profiles[selection] if 0 <= selection < len(self._profiles) else None

    def _refresh_profiles(self, select_id=None):
        if not hasattr(self, "profile_list"):
            return
        module = self._profile_module()
        default_id = self.profile_store.default_id(module)
        self._profiles = self.profile_store.list(module)
        self.profile_list.Set(
            tuple(profile.name for profile in self._profiles),
            tuple("Default" if profile.profile_id == default_id else "" for profile in self._profiles),
        )
        for index, profile in enumerate(self._profiles):
            if profile.profile_id == select_id:
                self.profile_list.SetSelection(index)
                break

    def _on_profile_module_changed(self, event):
        self._refresh_profiles()
        event.Skip()

    def _set_default_profile(self, event):
        profile = self._selected_profile()
        if profile is None:
            return
        try:
            self.profile_store.set_default(profile.module, profile.profile_id)
            self._refresh_profiles(profile.profile_id)
        except (OSError, ValueError) as error:
            message_box(str(error), "Could not set default", wx.OK | wx.ICON_ERROR, self)

    def _clear_default_profile(self, event):
        try:
            self.profile_store.set_default(self._profile_module(), None)
            self._refresh_profiles()
        except (OSError, ValueError) as error:
            message_box(str(error), "Could not clear default", wx.OK | wx.ICON_ERROR, self)

    def _delete_profile(self, event):
        profile = self._selected_profile()
        if profile is None:
            return
        answer = message_box(
            "Delete the profile “{}”?".format(profile.name),
            "Delete profile",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
            self,
        )
        if answer != wx.YES:
            return
        try:
            self.profile_store.delete(profile.module, profile.profile_id)
            self._refresh_profiles()
        except (OSError, ValueError, LookupError) as error:
            message_box(str(error), "Could not delete profile", wx.OK | wx.ICON_ERROR, self)

    def _build_fonts_page(self):
        root = wx.BoxSizer(wx.VERTICAL)
        self.fonts_page.SetSizer(root)
        heading_row = wx.BoxSizer(wx.HORIZONTAL)
        heading_row.Add(self._heading(self.fonts_page, "Typeface library"), 1, wx.ALIGN_CENTER_VERTICAL)
        self.refresh_catalog_button = ThemedActionButton(self.fonts_page, "Refresh Google catalog", self._refresh_font_catalog_online)
        heading_row.Add(self.refresh_catalog_button, 0)
        root.AddSpacer(16)
        root.Add(heading_row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        root.AddSpacer(4)
        help_text = self.fonts_page.note("Find fonts, add the faces you want, then mark your favourites.")
        root.Add(help_text, 0, wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        root.AddSpacer(12)

        columns = wx.BoxSizer(wx.HORIZONTAL)
        self._font_columns = columns
        self.fonts_page.Bind(wx.EVT_SIZE, self._on_fonts_page_size)
        page = self.fonts_page
        available_box = wx.BoxSizer(wx.VERTICAL)
        available_box.Add(self._section(page, "Find fonts"), 0, wx.BOTTOM, 10)
        source_fields = FieldFlow()
        self.font_source_choice = ThemedChoice(page, choices=("Google Fonts", "System fonts"))
        self.font_source_choice.SetSelection(0)
        self.font_source_choice.Bind(wx.EVT_CHOICE, self._on_font_source_changed)
        source_fields.add_field(_labelled(page, "Source"), self.font_source_choice)
        self.font_search = ThemedTextField(page)
        self.font_search.SetDescriptiveText("Family name")
        self.font_search.Bind(wx.EVT_TEXT, self._on_font_search_changed)
        source_fields.add_field(_labelled(page, "Search"), self.font_search)
        available_box.Add(source_fields, 0, wx.EXPAND)
        self.font_symbol_filter = ThemedCheckBox(page, label="Likely to include Ω / math symbols")
        self.font_symbol_filter.SetToolTip("A fast filter that uses Google's own tags. Exact symbol coverage is shown after selecting a face.")
        self.font_symbol_filter.Bind(wx.EVT_CHECKBOX, self._on_font_symbol_filter_changed)
        available_box.Add(self.font_symbol_filter, 0, wx.TOP, 8)
        self.available_font_list = ThemedListBox(page)
        self.available_font_list.SetMinSize(wx.Size(200, 200))
        # Compatibility alias retained for saved UI checks and third-party
        # customizations that used the former catalog control name.
        self.font_catalog_list = self.available_font_list
        self.available_font_list.Bind(wx.EVT_LISTBOX, self._on_available_font_selection)
        available_box.Add(self.available_font_list, 1, wx.EXPAND | wx.TOP | wx.BOTTOM, 8)
        self.available_action_button = ThemedActionButton(page, "Install selected Google faces…", self._activate_selected_font)
        self.available_action_button.Enable(False)
        available_box.Add(self.available_action_button, 0)
        columns.Add(available_box, 1, wx.EXPAND | wx.RIGHT, 0)
        columns.Add(PAGE_MARGIN, PAGE_MARGIN)  # also between the lists when stacked

        active_box = wx.BoxSizer(wx.VERTICAL)
        active_box.Add(self._section(page, "Activated Kobee fonts"), 0, wx.BOTTOM, 10)
        self._active_note = _labelled(page, "")
        active_box.Add(self._active_note, 0, wx.EXPAND)
        self.activated_font_list = ThemedListBox(page)
        self.activated_font_list.SetMinSize(wx.Size(200, 200))
        # See the matching source-list alias above. Keep the old public
        # attribute available while the page now presents activated fonts.
        self.installed_font_list = self.activated_font_list
        self.activated_font_list.Bind(wx.EVT_LISTBOX, self._on_activated_font_selection)
        active_box.Add(self.activated_font_list, 1, wx.EXPAND | wx.TOP | wx.BOTTOM, 8)
        active_actions = wx.WrapSizer(wx.HORIZONTAL, flags=0)
        self.font_favourite_button = ThemedActionButton(page, "Add favourite", self._toggle_activated_favourite)
        self.deactivate_font_button = ThemedActionButton(page, "Remove", self._deactivate_selected_font)
        self.repair_font_button = ThemedActionButton(page, "Repair missing", self._repair_activated_font)
        for button in (self.font_favourite_button, self.deactivate_font_button, self.repair_font_button):
            active_actions.Add(button, 0, wx.RIGHT, 5)
        active_box.Add(active_actions, 0, wx.EXPAND)
        columns.Add(active_box, 1, wx.EXPAND)
        root.Add(columns, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        root.AddSpacer(14)

        # The sample is drawn on the board, as it would look when placed.
        strip = SurfacePanel(page, "board", grid="board_grid")
        strip_root = wx.BoxSizer(wx.HORIZONTAL)
        strip.SetSizer(strip_root)
        fields = wx.BoxSizer(wx.VERTICAL)
        fields.Add(styled_text(strip, "Preview", "on_board", 1.2, "medium"), 0, wx.BOTTOM, 10)
        self.font_face_choice = ThemedChoice(strip, choices=("Regular",), on_board=True)
        self.font_face_choice.Bind(wx.EVT_CHOICE, self._on_font_preview_changed)
        self.font_preview_text = ThemedTextField(strip, value="R1  10kΩ  4.7µF  ±1°", on_board=True)
        self.font_preview_text.editor.SetMaxLength(80)
        self.font_preview_text.Bind(wx.EVT_TEXT, self._on_font_preview_changed)
        for label, control in (("Face", self.font_face_choice), ("Sample", self.font_preview_text)):
            row = wx.BoxSizer(wx.HORIZONTAL)
            caption = styled_text(strip, label, "on_board", 0.93)
            caption.SetMinSize(wx.Size(54, -1))
            row.Add(caption, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
            control.SetName(label)
            control.SetMinSize(wx.Size(150, 34))
            row.Add(control, 0)
            fields.Add(row, 0, wx.BOTTOM, 8)
        strip_root.Add(fields, 0, wx.LEFT | wx.TOP, 16)
        strip_root.InsertSpacer(0, PAGE_MARGIN - 16)
        shown = wx.BoxSizer(wx.VERTICAL)
        self.font_preview = FontPreviewPanel(strip)
        shown.Add(self.font_preview, 1, wx.EXPAND)
        self.font_status = StatusText(strip, "Select a font from either column to preview it.")
        self.font_status.SetMinSize(wx.Size(60, -1))
        shown.Add(self.font_status, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 14)
        strip_root.Add(shown, 1, wx.EXPAND)
        root.Add(strip, 0, wx.EXPAND)
        self._font_catalog = self.font_store.load_catalog()
        self._visible_font_catalog = ()
        self._visible_system_fonts = ()
        self._activated_fonts = ()
        self._preview_font = None
        self._refresh_available_fonts()
        self._refresh_activated_fonts()

    def _on_fonts_page_size(self, event):
        width = self.fonts_page.GetClientSize().width
        orientation = wx.VERTICAL if width < 620 else wx.HORIZONTAL
        room = width - 2 * PAGE_MARGIN
        set_wrapped_label(
            self._active_note,
            "Fonts you add here appear in Kobee's typeface picker. Built-in fonts are always available.",
            max(180, room if orientation == wx.VERTICAL else (room - PAGE_MARGIN) // 2),
        )
        if self._font_columns.GetOrientation() != orientation:
            self._font_columns.SetOrientation(orientation)
            self.fonts_page.Layout()
            self.fonts_page.FitInside()
        event.Skip()

    def _using_google_fonts(self):
        return self.font_source_choice.GetStringSelection() == "Google Fonts"

    def _refresh_available_fonts(self, selected_name=None):
        query = self.font_search.GetValue().strip().casefold()
        if self._using_google_fonts():
            symbols_only = self.font_symbol_filter.GetValue()
            self._visible_font_catalog = tuple(
                item for item in self._font_catalog
                if query in str(item.get("family", "")).casefold()
                and (not symbols_only or catalog_family_likely_supports_symbols(item))
            )
            self.available_font_list.Set(tuple(
                str(item.get("family", "Unnamed")) for item in self._visible_font_catalog
            ), tuple(
                str(item.get("category", "")) for item in self._visible_font_catalog
            ))
            if selected_name:
                for index, item in enumerate(self._visible_font_catalog):
                    if item.get("family") == selected_name:
                        self.available_font_list.SetSelection(index)
                        break
            self.available_action_button.SetLabel("Install selected Google faces…")
            self.available_action_button.Enable(self.available_font_list.GetSelection() != wx.NOT_FOUND)
            if not self._visible_font_catalog and not query:
                self.font_status.SetLabel("No Google Fonts catalog is cached yet. Use Refresh Google catalog to load it.")
        else:
            self._visible_system_fonts = tuple(
                name for name in self._system_font_names if query in name.casefold()
            )
            self.available_font_list.Set(self._visible_system_fonts, tuple(
                "Added" if name in self._enabled_system_font_names else "" for name in self._visible_system_fonts
            ))
            if selected_name in self._visible_system_fonts:
                self.available_font_list.SetSelection(self._visible_system_fonts.index(selected_name))
            self.available_action_button.SetLabel("Add selected system font")
            self.available_action_button.Enable(self.available_font_list.GetSelection() != wx.NOT_FOUND)
        self.font_symbol_filter.Show(self._using_google_fonts())
        self.fonts_page.Layout()

    # Retained as the small entry point used after an online catalog refresh.
    def _refresh_font_catalog(self):
        self._refresh_available_fonts()

    def _on_font_source_changed(self, event):
        self.available_font_list.SetSelection(wx.NOT_FOUND)
        self._preview_font = None
        self.font_face_choice.SetItems(("Regular",))
        self.font_face_choice.SetSelection(0)
        self.font_preview.set_message("Select a font from either column to preview it")
        self._refresh_available_fonts()
        event.Skip()

    def _on_font_search_changed(self, event):
        self._refresh_available_fonts()
        event.Skip()

    def _on_font_symbol_filter_changed(self, event):
        self._refresh_available_fonts()
        event.Skip()

    @staticmethod
    def _font_face_keys(family):
        return tuple(str(key) for key in (family.get("fonts") or {"400": {}}))

    @staticmethod
    def _font_face_label(key):
        return "{} {}".format(key.rstrip("i"), "Italic" if key.endswith("i") else "Regular")

    def _selected_available_font(self):
        index = self.available_font_list.GetSelection()
        if self._using_google_fonts():
            return self._visible_font_catalog[index] if 0 <= index < len(self._visible_font_catalog) else None
        return self._visible_system_fonts[index] if 0 <= index < len(self._visible_system_fonts) else None

    def _built_in_fonts(self):
        font_dir = Path(__file__).resolve().parents[1] / "fonts"
        return tuple(sorted(path.stem for path in font_dir.iterdir() if path.suffix.lower() in (".ttf", ".otf")))

    def _refresh_activated_fonts(self, selected_renderer=None):
        items = []
        for name in self._built_in_fonts():
            items.append({"kind": "built_in", "renderer": name, "label": "Built-in · {}".format(name)})
        for name in sorted(self._enabled_system_font_names, key=str.casefold):
            if name in self._system_font_names:
                items.append({"kind": "system", "renderer": name, "label": "System · {}".format(name)})
        for face in self.font_store.records():
            items.append({"kind": "google", "renderer": face.renderer_name, "face": face, "label": "Google · {}".format(face.display_name)})
        self._activated_fonts = tuple(items)
        self.activated_font_list.Set(
            tuple(item["label"] for item in self._activated_fonts),
            tuple("★" if item["renderer"] in self._favourite_font_names else "" for item in self._activated_fonts),
        )
        for index, item in enumerate(self._activated_fonts):
            if item["renderer"] == selected_renderer:
                self.activated_font_list.SetSelection(index)
                break
        self._update_activated_font_actions()

    def _selected_activated_font(self):
        index = self.activated_font_list.GetSelection()
        return self._activated_fonts[index] if 0 <= index < len(self._activated_fonts) else None

    def _update_activated_font_actions(self):
        item = self._selected_activated_font()
        can_manage = item is not None
        self.font_favourite_button.Enable(can_manage)
        self.deactivate_font_button.Enable(can_manage and item["kind"] != "built_in")
        self.repair_font_button.Enable(bool(can_manage and item["kind"] == "google" and item["face"].missing))
        if item:
            self.font_favourite_button.SetLabel(
                "Remove favourite" if item["renderer"] in self._favourite_font_names else "Add favourite"
            )
            self.deactivate_font_button.SetToolTip(
                "Remove from Kobee" if item["kind"] == "system" else "Remove the downloaded font"
            )

    def _on_available_font_selection(self, event):
        selected = self._selected_available_font()
        if selected is None:
            return
        if self._using_google_fonts():
            keys = self._font_face_keys(selected)
            self.font_face_choice.SetItems(tuple(self._font_face_label(key) for key in keys))
            self.font_face_choice.SetSelection(keys.index("400") if "400" in keys else 0)
            self._preview_font = {"kind": "google_catalog", "family": str(selected.get("family", ""))}
        else:
            self.font_face_choice.SetItems(("System default",))
            self.font_face_choice.SetSelection(0)
            self._preview_font = {"kind": "system", "renderer": str(selected)}
        self.available_action_button.Enable(True)
        self._start_font_preview()
        event.Skip()

    def _on_activated_font_selection(self, event):
        item = self._selected_activated_font()
        if item is None:
            return
        self._preview_font = item
        if item["kind"] == "google":
            face = item["face"]
            self.font_face_choice.SetItems(("{} {}".format(face.weight, face.style.title()),))
        elif item["kind"] == "system":
            self.font_face_choice.SetItems(("System default",))
        else:
            self.font_face_choice.SetItems(("Built-in",))
        self.font_face_choice.SetSelection(0)
        self._update_activated_font_actions()
        self._start_font_preview()
        event.Skip()

    def _on_font_preview_changed(self, event):
        # Text editing uses the already-renderable cached face and does not
        # initiate a catalog-wide operation.  A generation token coalesces the
        # rapid events emitted while typing or changing a face.
        self._font_preview_timer.StartOnce(240)
        event.Skip()

    def _on_font_preview_timer(self, event):
        self._start_font_preview()

    def _selected_preview_face(self):
        selected = self._preview_font
        if not selected or selected.get("kind") != "google_catalog":
            return None
        family = next((item for item in self._visible_font_catalog if item.get("family") == selected.get("family")), None)
        if family is None:
            return None
        keys = self._font_face_keys(family)
        index = self.font_face_choice.GetSelection()
        if not 0 <= index < len(keys):
            return None
        key = keys[index]
        return str(family.get("family", "")), int(key.rstrip("i")), "italic" if key.endswith("i") else "normal"

    def _start_font_preview(self):
        if not self.accepts_background_results():
            return
        selected_item = self._preview_font
        if selected_item is None:
            self.font_preview.set_message("Select a font from either column to preview it")
            return
        sample = self.font_preview_text.GetValue().strip() or "R1  10kΩ  4.7µF  ±1°"
        if selected_item.get("kind") == "system":
            renderer_name = selected_item["renderer"]
            path = self._system_font_paths.get(renderer_name)
            if path is None or not path.is_file():
                self.font_preview.set_message("System font file is unavailable")
                self.font_status.SetLabel("{} is no longer available on this computer.".format(renderer_name))
                return
            self._render_preview_path(path, renderer_name, sample, renderer_name)
            return
        if selected_item.get("kind") == "built_in":
            renderer_name = selected_item["renderer"]
            path = next((path for path in (Path(__file__).resolve().parents[1] / "fonts").iterdir() if path.stem == renderer_name), None)
            if path is None:
                self.font_preview.set_message("Built-in font is unavailable")
                return
            self._render_preview_path(path, renderer_name, sample, renderer_name)
            return
        if selected_item.get("kind") == "google":
            face = selected_item["face"]
            if face.missing or not face.path.is_file():
                self.font_preview.set_message("Downloaded font file is missing")
                self.font_status.SetLabel("Repair this downloaded Google font before previewing it.")
                return
            self._render_preview_path(face.path, face.renderer_name, sample, face.display_name)
            return

        selected = self._selected_preview_face()
        if selected is None:
            self.font_preview.set_message("Select a Google Font family to preview it")
            return
        family, weight, style = selected
        self._font_preview_generation += 1
        generation = self._font_preview_generation
        self.font_preview.set_message("Loading {}…".format(family))
        self.font_status.SetLabel("Loading one selected face for preview…")

        installed = next((
            face for face in self.font_store.list()
            if face.family == family and face.weight == weight and face.style == style
        ), None)
        if installed is not None:
            self._font_preview_ready(
                generation, family, weight, style, sample,
                (installed.path, installed.source_url, True), None, False,
            )
            return
        if self._font_preview_loading:
            # The completion callback will restart using the newest selected
            # face/sample.  Never fan out network work while someone browses
            # rapidly through the 1,900-family catalog.
            return
        self._font_preview_loading = True

        def worker():
            try:
                result, error = self.font_store.preview_face(family, weight, style), None
            except Exception as caught:
                result, error = None, caught
            wx.CallAfter(self._font_preview_ready, generation, family, weight, style, sample, result, error, True)
        threading.Thread(target=worker, daemon=True).start()

    def _render_preview_path(self, path, renderer_name, sample, display_name):
        # Invalidate an in-flight Google preview before immediately rendering
        # an activated system/built-in/downloaded font.
        self._font_preview_generation += 1
        if self.font_preview_renderer is None:
            self.font_preview.set_message("Preview renderer is unavailable in this session")
            return
        try:
            missing = missing_font_glyphs(path, PCB_SYMBOL_GLYPHS)
            artwork = self.font_preview_renderer(path, renderer_name, sample)
            self.font_preview.set_artwork(artwork)
            coverage = "Includes common PCB symbols (Ω µ μ ° ±)." if not missing else "Missing common symbols: {}.".format(" ".join(missing))
            self.font_status.SetLabel("Previewing {}. {}".format(display_name, coverage))
        except Exception as caught:
            self.font_preview.set_message("Preview unavailable")
            self.font_status.SetLabel("Could not preview {}: {}".format(display_name, caught))

    def _font_preview_ready(self, generation, family, weight, style, sample, result, error, from_worker=True):
        if from_worker:
            self._font_preview_loading = False
        if not self.accepts_background_results():
            return
        if generation != self._font_preview_generation:
            self._start_font_preview()
            return
        if error is not None:
            self.font_preview.set_message("Preview unavailable")
            self.font_status.SetLabel("Could not preview {}: {}".format(family, error))
            return
        if self.font_preview_renderer is None:
            self.font_preview.set_message("Preview renderer is unavailable in this session")
            return
        path, _source_url, cached = result
        renderer_name = "__kobee_preview_{}".format(self.font_store._preview_key(family, weight, style)[:16])
        try:
            missing = missing_font_glyphs(path, PCB_SYMBOL_GLYPHS)
            artwork = self.font_preview_renderer(path, renderer_name, sample)
            self.font_preview.set_artwork(artwork)
            source_note = " from the offline cache" if cached else ""
            coverage_note = (
                " Includes common PCB symbols (Ω µ μ ° ±)."
                if not missing else
                " Missing common symbols: {}.".format(" ".join(missing))
            )
            self.font_status.SetLabel("Previewing {} {} {}{}.{}".format(
                family, weight, style.title(), source_note, coverage_note
            ))
        except Exception as caught:
            self.font_preview.set_message("Preview unavailable")
            self.font_status.SetLabel("Could not render {}: {}".format(family, caught))

    def _activate_selected_font(self, event=None):
        selected = self._selected_available_font()
        if selected is None:
            message_box("Select a font from the left column first.", "Choose a font", wx.OK | wx.ICON_INFORMATION, self)
            return
        if not self._using_google_fonts():
            self._enabled_system_font_names.add(str(selected))
            self._refresh_available_fonts(str(selected))
            self._refresh_activated_fonts(str(selected))
            self.font_status.SetLabel("{} is activated. Save settings to use it in Kobee's typeface picker.".format(selected))
            return
        self._install_font_faces(event)

    def _repair_activated_font(self, event=None):
        item = self._selected_activated_font()
        if item is None or item["kind"] != "google" or not item["face"].missing:
            return
        face = item["face"]
        self.repair_font_button.Disable()
        self.font_status.SetLabel("Redownloading {}…".format(face.display_name))
        def worker():
            try: repaired, error = self.font_store.repair(face.face_id), None
            except Exception as caught: repaired, error = None, caught
            wx.CallAfter(self._font_repair_finished, repaired, error)
        threading.Thread(target=worker, daemon=True).start()

    def _font_repair_finished(self, repaired, error):
        if not self.accepts_background_results():
            return
        selected = self._selected_activated_font()
        self._refresh_activated_fonts(selected["renderer"] if selected else None)
        if error is not None:
            self.font_status.SetLabel("Could not redownload font: {}".format(error)); return
        self.restart_editor = True
        # A preview holds the immutable pre-repair face, including missing=True.
        # Refresh only that face; a download must not take over another preview.
        preview = self._preview_font
        if (preview and preview.get("kind") == "google"
                and preview["face"].face_id == repaired.face_id):
            self._preview_font = dict(preview, face=repaired)
            self._start_font_preview()
        self.font_status.SetLabel("Restored {} and retained its saved font identity.".format(repaired.display_name))

    def _refresh_font_catalog_online(self, event=None):
        self.font_status.SetLabel("Refreshing Google Fonts catalog…")
        def worker():
            try: result, error = self.font_store.refresh_catalog(), None
            except Exception as caught: result, error = (), caught
            wx.CallAfter(self._font_catalog_finished, result, error)
        threading.Thread(target=worker, daemon=True).start()

    def _font_catalog_finished(self, result, error):
        if not self.accepts_background_results():
            return
        if error is not None:
            self.font_status.SetLabel("Could not refresh; using the offline catalog: {}".format(error)); return
        self._font_catalog = result; self._refresh_available_fonts()
        self.font_status.SetLabel("Catalog refreshed: {} families.".format(len(result)))

    def _install_font_faces(self, event):
        selection = self.available_font_list.GetSelection()
        if not 0 <= selection < len(self._visible_font_catalog):
            message_box(
                "Select a Google Font family from the Available families list first.",
                "Choose a font family", wx.OK | wx.ICON_INFORMATION, self,
            )
            return
        family = self._visible_font_catalog[selection]
        face_keys = self._font_face_keys(family)
        choices = tuple(self._font_face_label(key) for key in face_keys)
        chooser = TickPrompt(self, "Choose one or more faces to install", str(family.get("family", "Google Font")), choices)
        if len(choices) == 1:
            chooser.SetSelections([0])
        try:
            if chooser.ShowModal() != wx.ID_OK:
                return
            if not chooser.GetSelections():
                self.font_status.SetLabel("No faces selected; nothing was downloaded.")
                message_box(
                    "No faces were ticked, so nothing was installed.",
                    "Install font", wx.OK | wx.ICON_INFORMATION, self,
                )
                return
            selected = tuple(face_keys[index] for index in chooser.GetSelections())
        finally: chooser.Destroy()
        self.available_action_button.Disable(); self.font_status.SetLabel("Downloading selected font faces…")
        def worker():
            installed, failures = [], []
            for key in selected:
                try: installed.append(self.font_store.download_google_face(str(family["family"]), int(key.rstrip("i")), "italic" if key.endswith("i") else "normal"))
                except Exception as error: failures.append("{}: {}".format(key, error))
            wx.CallAfter(self._font_install_finished, installed, failures)
        threading.Thread(target=worker, daemon=True).start()

    def _font_install_finished(self, installed, failures):
        if not self.accepts_background_results():
            return
        self.available_action_button.Enable()
        self._refresh_activated_fonts(installed[0].renderer_name if installed else None)
        self.restart_editor = self.restart_editor or bool(installed)
        message = "Installed {} face(s).{}".format(
            len(installed), " " + "; ".join(failures) if failures else ""
        )
        self.font_status.SetLabel(message)
        if failures:
            message_box(
                "Some selected Google Font faces could not be installed.\n\n{}".format("\n".join(failures)),
                "Font download issue", wx.OK | wx.ICON_WARNING, self,
            )
        elif installed:
            message_box(
                "Installed {} face(s). They are now available in Kobee's typeface pickers.".format(len(installed)),
                "Google Fonts", wx.OK | wx.ICON_INFORMATION, self,
            )

    def _toggle_activated_favourite(self, event=None):
        item = self._selected_activated_font()
        if item is None:
            return
        renderer = item["renderer"]
        if renderer in self._favourite_font_names:
            self._favourite_font_names.discard(renderer)
        else:
            self._favourite_font_names.add(renderer)
        self._refresh_activated_fonts(renderer)

    def _deactivate_selected_font(self, event=None):
        item = self._selected_activated_font()
        if item is None or item["kind"] == "built_in":
            return
        if item["kind"] == "system":
            self._enabled_system_font_names.discard(item["renderer"])
            self._refresh_available_fonts(item["renderer"])
            self._refresh_activated_fonts()
            self.font_status.SetLabel("{} was removed from Kobee's activated system fonts.".format(item["renderer"]))
            return
        face = item["face"]
        if message_box(
            "Remove downloaded Google Font “{}” from Kobee?".format(face.display_name),
            "Remove downloaded font", wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self,
        ) != wx.YES:
            return
        try:
            self.font_store.delete(face.face_id)
            self._favourite_font_names.discard(face.renderer_name)
            self.restart_editor = True
            self._refresh_activated_fonts()
            self.font_status.SetLabel("Removed {} from Kobee.".format(face.display_name))
        except (OSError, LookupError, ValueError) as error:
            message_box(str(error), "Could not remove font", wx.OK | wx.ICON_ERROR, self)

    def _build_components_page(self):
        root = wx.BoxSizer(wx.VERTICAL); self.components_page.SetSizer(root)
        root.AddSpacer(20)
        root.Add(self._heading(self.components_page, "Custom component dimensions"), 0, wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        root.AddSpacer(8)
        scopes = ["My library"] + (["This project"] if self.project_component_store is not None else [])
        self.component_scope = ThemedChoice(self.components_page, choices=scopes); self.component_scope.SetSelection(0)
        self.component_scope.Bind(wx.EVT_CHOICE, lambda event: self._refresh_components())
        fields = FieldFlow(); fields.add_field(_labelled(self.components_page, "Scope"), self.component_scope, wide=True)
        root.Add(fields, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN); root.AddSpacer(13)
        self.component_list = ThemedListBox(self.components_page); root.Add(self.component_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        actions = wx.WrapSizer(wx.HORIZONTAL, flags=0)
        for title, handler in (("Add preset…", self._add_component), ("Edit selected…", self._edit_component), ("Delete selected", self._delete_component)):
            actions.Add(ThemedActionButton(self.components_page, title, handler), 0, wx.RIGHT, 6)
        root.Add(actions, 0, wx.ALL, PAGE_MARGIN); self._refresh_components()

    def _measurement_unit(self):
        """The unit chosen on the General page, also before it is saved."""
        return MeasurementUnit.MILS if self.unit_choice.GetStringSelection() == "Mils (mil)" else MeasurementUnit.MILLIMETRES

    def _component_store(self):
        return self.project_component_store if self.component_scope.GetStringSelection() == "This project" and self.project_component_store is not None else self.global_component_store

    def _refresh_components(self):
        self._components = self._component_store().list()
        unit = self._measurement_unit()
        self.component_list.Set(
            tuple(item.name for item in self._components),
            tuple(
                "{:.{digits}f} × {:.{digits}f} {}".format(
                    from_millimetres(item.width_mm, unit), from_millimetres(item.height_mm, unit), unit.value,
                    digits=2 if unit is MeasurementUnit.MILLIMETRES else 1,
                ) for item in self._components
            ),
        )

    def _component_dialog(self, preset=None):
        dialog = ComponentPresetDetailsDialog(self, preset, self._measurement_unit())
        try:
            if dialog.ShowModal() != wx.ID_OK: return
            saved = self._component_store().save(*dialog.values(), preset_id=preset.preset_id if preset else None)
            self.restart_editor = True; self._refresh_components()
            for index, item in enumerate(self._components):
                if item.preset_id == saved.preset_id: self.component_list.SetSelection(index)
        except (OSError, ValueError) as error: message_box(str(error), "Could not save component preset", wx.OK | wx.ICON_ERROR, self)
        finally: dialog.Destroy()

    def _add_component(self, event=None): self._component_dialog()
    def _edit_component(self, event=None):
        index = self.component_list.GetSelection()
        if 0 <= index < len(self._components): self._component_dialog(self._components[index])
    def _delete_component(self, event=None):
        index = self.component_list.GetSelection()
        if not 0 <= index < len(self._components): return
        item = self._components[index]
        if message_box("Delete component preset “{}”?".format(item.name), "Delete preset", wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self) != wx.YES: return
        try: self._component_store().delete(item.preset_id); self.restart_editor = True; self._refresh_components()
        except (OSError, LookupError, ValueError) as error: message_box(str(error), "Could not delete preset", wx.OK | wx.ICON_ERROR, self)

    def _build_upload_page(self):
        root = wx.BoxSizer(wx.VERTICAL)
        self.upload_page.SetSizer(root)
        root.AddSpacer(20)
        root.Add(self._heading(self.upload_page, "Custom SVG assets"), 0, wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        root.AddSpacer(8)
        filters = FieldFlow()
        scopes = ["My library"]
        if self.project_asset_store is not None:
            scopes.append("This project")
        self.scope_choice = ThemedChoice(self.upload_page, choices=scopes)
        self.scope_choice.SetSelection(0)
        self.scope_choice.Bind(wx.EVT_CHOICE, self._on_upload_filter_changed)
        filters.add_field(_labelled(self.upload_page, "Scope"), self.scope_choice)
        namespace_choices = ("Icons", "Graphics")
        self.namespace_choice = ThemedChoice(self.upload_page, choices=namespace_choices)
        self.namespace_choice.SetSelection(0)
        self.namespace_choice.Bind(wx.EVT_CHOICE, self._on_upload_filter_changed)
        filters.add_field(_labelled(self.upload_page, "Type"), self.namespace_choice)
        root.Add(filters, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        root.AddSpacer(13)

        asset_body = wx.BoxSizer(wx.HORIZONTAL)
        self.upload_list = ThemedListBox(self.upload_page)
        self.upload_list.SetMinSize(wx.Size(140, 120))
        self.upload_list.Bind(wx.EVT_LISTBOX, self._on_upload_selection)
        asset_body.Add(self.upload_list, 1, wx.EXPAND | wx.RIGHT, 8)
        preview_box = wx.BoxSizer(wx.VERTICAL)
        self.asset_preview = FontPreviewPanel(self.upload_page)
        self.asset_preview.SetMinSize(wx.Size(200, 230))
        preview_box.Add(self.asset_preview, 1, wx.EXPAND)
        self.asset_preview_status = _labelled(self.upload_page, "Select an asset to preview it")
        preview_box.Add(self.asset_preview_status, 0, wx.EXPAND | wx.TOP, 8)
        asset_body.Add(preview_box, 0, wx.EXPAND)
        root.Add(asset_body, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        actions = wx.WrapSizer(wx.HORIZONTAL, flags=0)
        upload = ThemedActionButton(self.upload_page, "Upload SVG…", lambda: self._upload_svg(None))
        self.upload_png_button = ThemedActionButton(self.upload_page, "Convert PNG…", lambda: self._upload_png(None))
        self.edit_png_button = ThemedActionButton(self.upload_page, "Edit PNG trace…", lambda: self._edit_png_trace(None))
        self.add_variant_button = ThemedActionButton(self.upload_page, "Add variant…", lambda: self._upload_variant(None))
        delete = ThemedActionButton(self.upload_page, "Delete selected", lambda: self._delete_upload(None))
        self.delete_upload_button = delete
        actions.Add(upload, 0, wx.RIGHT, 6)
        actions.Add(self.upload_png_button, 0, wx.RIGHT, 6)
        actions.Add(self.edit_png_button, 0, wx.RIGHT, 6)
        actions.Add(self.add_variant_button, 0, wx.RIGHT, 6)
        actions.Add(delete, 0)
        root.Add(actions, 0, wx.ALL, PAGE_MARGIN)
        if self.project_asset_store is None:
            root.Add(
                self.upload_page.note("Save the KiCad board to enable project-only uploads."),
                0,
                wx.LEFT | wx.RIGHT | wx.BOTTOM,
                PAGE_MARGIN,
            )
        self._refresh_uploads()

    def _build_quick_labels_page(self):
        root = wx.BoxSizer(wx.VERTICAL)
        self.quick_labels_page.SetSizer(root)
        root.AddSpacer(20)
        root.Add(self._heading(self.quick_labels_page, "Quick labels"), 0, wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        root.AddSpacer(8)
        helper = self.quick_labels_page.note("Create personal or project labels here. Bundled labels are protected, so app updates never overwrite your changes.")
        root.Add(helper, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        scopes = ["My library"] + (["This project"] if self.project_label_store is not None else [])
        self.label_scope_choice = ThemedChoice(self.quick_labels_page, choices=scopes)
        self.label_scope_choice.Bind(wx.EVT_CHOICE, lambda event: self._refresh_quick_labels())
        fields = FieldFlow(); fields.add_field(_labelled(self.quick_labels_page, "Save in"), self.label_scope_choice, wide=True)
        root.Add(fields, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN); root.AddSpacer(13)
        self.quick_label_list = ThemedListBox(self.quick_labels_page)
        root.Add(self.quick_label_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        actions = wx.WrapSizer(wx.HORIZONTAL, flags=0)
        for title, handler in (("Add quick label…", self._add_quick_label), ("Edit selected…", self._edit_quick_label), ("Delete selected", self._delete_quick_label)):
            button = ThemedActionButton(self.quick_labels_page, title, lambda handler=handler: handler(None))
            actions.Add(button, 0, wx.RIGHT, 6)
        root.Add(actions, 0, wx.ALL, PAGE_MARGIN)
        self._refresh_quick_labels()

    def _label_store(self) -> QuickLabelStore:
        if self.label_scope_choice.GetStringSelection() == "This project" and self.project_label_store is not None:
            return self.project_label_store
        return self.global_label_store

    def _refresh_quick_labels(self, select_id=None):
        if not hasattr(self, "quick_label_list"):
            return
        self._quick_labels = self._label_store().list()
        self.quick_label_list.Set(
            tuple(label.text for label in self._quick_labels),
            tuple(label.category for label in self._quick_labels),
        )
        for row, label in enumerate(self._quick_labels):
            if label.preset_id == select_id:
                self.quick_label_list.SetSelection(row)

    def _selected_quick_label(self):
        selection = self.quick_label_list.GetSelection()
        return self._quick_labels[selection] if 0 <= selection < len(self._quick_labels) else None

    def _edit_label_dialog(self, label=None):
        dialog = QuickLabelDetailsDialog(self, self.symbol_catalog, label=label)
        try:
            if dialog.ShowModal() != wx.ID_OK:
                return
            text, category, symbol_id, variant = dialog.values()
            saved = self._label_store().save(text, category, symbol_id, variant, label.preset_id if label else None)
            self._refresh_quick_labels(saved.preset_id)
        except (OSError, ValueError) as error:
            message_box(str(error), "Could not save quick label", wx.OK | wx.ICON_ERROR, self)
        finally:
            dialog.Destroy()

    def _add_quick_label(self, event):
        self._edit_label_dialog()

    def _edit_quick_label(self, event):
        label = self._selected_quick_label()
        if label is not None:
            self._edit_label_dialog(label)

    def _delete_quick_label(self, event):
        label = self._selected_quick_label()
        if label is None:
            return
        if message_box("Delete quick label “{}”?".format(label.text), "Delete quick label", wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self) != wx.YES:
            return
        try:
            self._label_store().delete(label.preset_id)
            self._refresh_quick_labels()
        except (OSError, LookupError) as error:
            message_box(str(error), "Could not delete quick label", wx.OK | wx.ICON_ERROR, self)

    def _visibility_entries(self):
        if self._visibility_kind == "Symbols":
            return tuple((item.asset_id, "{}  ·  {}{}".format(item.category, item.name, " — " + item.variant.replace("_", " ").title() if item.variant != "default" else "")) for item in self.symbol_catalog.symbols if item.source == "bundle")
        return tuple((item.preset_id, item.text) for item in self.symbol_catalog.labels if item.source == "bundle")

    def _select_visibility_kind(self, kind):
        self._visibility_kind = kind
        for button, button_kind in (
            (self.visibility_symbol_button, "Symbols"),
            (self.visibility_label_button, "Quick labels"),
        ):
            button.set_active(button_kind == kind)
        self._refresh_visibility()

    def _on_visibility_selection(self, event):
        self._update_visibility_actions()
        event.Skip()

    def _update_visibility_actions(self):
        if not hasattr(self, "hide_visibility_button"):
            return
        index = self.visibility_list.GetSelection()
        if not 0 <= index < len(self._visibility_entries_current):
            self.hide_visibility_button.Enable(False)
            self.show_visibility_button.Enable(False)
            return
        identifier, _label = self._visibility_entries_current[index]
        hidden = self._hidden_symbol_ids if self._visibility_kind == "Symbols" else self._hidden_label_ids
        self.hide_visibility_button.Enable(identifier not in hidden)
        self.show_visibility_button.Enable(identifier in hidden)

    def _refresh_visibility(self):
        if not hasattr(self, "visibility_list"):
            return
        self._visibility_entries_current = self._visibility_entries()
        hidden = self._hidden_symbol_ids if self._visibility_kind == "Symbols" else self._hidden_label_ids
        self.visibility_list.SetVisibilityRows(
            tuple(label for _identifier, label in self._visibility_entries_current),
            tuple(identifier not in hidden for identifier, _label in self._visibility_entries_current),
        )
        self._update_visibility_actions()

    def _set_visibility(self, visible):
        index = self.visibility_list.GetSelection()
        if not 0 <= index < len(self._visibility_entries_current):
            return
        identifier, _label = self._visibility_entries_current[index]
        hidden = self._hidden_symbol_ids if self._visibility_kind == "Symbols" else self._hidden_label_ids
        if visible:
            hidden.discard(identifier)
        else:
            hidden.add(identifier)
        self._refresh_visibility()

    def _build_library_page(self):
        root = wx.BoxSizer(wx.VERTICAL)
        self.library_backup_page.SetSizer(root)
        root.AddSpacer(20)
        root.Add(self._heading(self.library_backup_page, "Kobee Studio data"), 0, wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        root.AddSpacer(8)
        info = self.library_backup_page.note("Your fonts, SVGs, component presets, quick labels, variable templates, Project Data field library, profiles, preferences, and hidden-item choices are stored outside the installed package at:\n{}".format(self.preferences_store.root))
        root.Add(info, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        note = self.library_backup_page.note("Create a data backup to move your complete setup to another machine. Restoring a backup replaces the current Kobee Studio data after confirmation, so it is an exact restore rather than a merge. Project-local kobee-project.json files stay beside their KiCad projects and should be committed with those projects.")
        root.Add(note, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        actions = wx.WrapSizer(wx.HORIZONTAL, flags=0)
        export = ThemedActionButton(self.library_backup_page, "Create data backup…", lambda: self._export_library(None))
        imported = ThemedActionButton(self.library_backup_page, "Restore data backup…", lambda: self._import_library(None))
        actions.Add(export, 0, wx.RIGHT, 6)
        actions.Add(imported, 0)
        root.Add(actions, 0, wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        root.AddStretchSpacer(1)
        root.Add(self._line(self.library_backup_page), 0, wx.EXPAND | wx.TOP | wx.BOTTOM, PAGE_MARGIN)
        warning = self.library_backup_page.note("Resetting removes every installed font, custom SVG, component preset, quick label, variable template, profile, preference, and hidden-item choice. Shipped defaults remain. This cannot be undone.")
        root.Add(warning, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        root.Add(ThemedActionButton(self.library_backup_page, "Reset data to shipped defaults…", lambda: self._reset_library(None)), 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)

        visibility_root = wx.BoxSizer(wx.VERTICAL)
        self.library_visibility_page.SetSizer(visibility_root)
        visibility_root.AddSpacer(20)
        visibility_root.Add(self._heading(self.library_visibility_page, "Bundled library visibility"), 0, wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        visibility_root.AddSpacer(8)
        message = self.library_visibility_page.note("Hide only the shipped item you select. Linked quick labels remain available unless you explicitly hide those too.")
        visibility_root.Add(message, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        visibility_tabs = wx.BoxSizer(wx.HORIZONTAL)
        self._visibility_kind = "Symbols"
        self.visibility_symbol_button = KobeeTab(
            self.library_visibility_page, "Symbols", lambda: self._select_visibility_kind("Symbols")
        )
        self.visibility_symbol_button.set_active(True)
        self.visibility_label_button = KobeeTab(
            self.library_visibility_page, "Quick labels", lambda: self._select_visibility_kind("Quick labels")
        )
        visibility_tabs.AddSpacer(PAGE_MARGIN - KobeeTab.GAPS["sub"])
        visibility_tabs.Add(self.visibility_symbol_button, 0)
        visibility_tabs.Add(self.visibility_label_button, 0)
        visibility_root.Add(visibility_tabs, 0, wx.BOTTOM, 12)
        visibility_actions = wx.WrapSizer(wx.HORIZONTAL, flags=0)
        self.hide_visibility_button = ThemedActionButton(self.library_visibility_page, "Hide selected", lambda: self._set_visibility(False))
        self.show_visibility_button = ThemedActionButton(self.library_visibility_page, "Show selected", lambda: self._set_visibility(True))
        visibility_actions.Add(self.hide_visibility_button, 0, wx.RIGHT, 6)
        visibility_actions.Add(self.show_visibility_button, 0)
        visibility_root.Add(visibility_actions, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        self.visibility_list = ThemedListBox(self.library_visibility_page)
        self.visibility_list.Bind(wx.EVT_LISTBOX, self._on_visibility_selection)
        visibility_root.Add(self.visibility_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        self._refresh_visibility()

        health_root = wx.BoxSizer(wx.VERTICAL)
        self.library_health_page.SetSizer(health_root)
        health_root.AddSpacer(20)
        health_root.Add(self._heading(self.library_health_page, "Data health"), 0, wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        health_root.AddSpacer(8)
        health_note = self.library_health_page.note("Kobee ignores malformed or untrusted local records rather than overwriting them. Scan to see those files, then make a non-destructive recovery copy before repairing or removing anything manually.")
        health_root.Add(health_note, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        health_actions = wx.WrapSizer(wx.HORIZONTAL, flags=0)
        health_actions.Add(ThemedActionButton(self.library_health_page, "Scan now", lambda: self._refresh_data_health()), 0, wx.RIGHT, 6)
        self.backup_health_button = ThemedActionButton(self.library_health_page, "Back up listed files", lambda: self._backup_data_health())
        health_actions.Add(self.backup_health_button, 0)
        health_root.Add(health_actions, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        self.data_health_list = ThemedListBox(self.library_health_page)
        health_root.Add(self.data_health_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        self._data_health_issues = ()
        self._refresh_data_health()

        info_root = wx.BoxSizer(wx.VERTICAL)
        self.info_page.SetSizer(info_root)
        info_root.AddSpacer(20)
        info_root.Add(self._heading(self.info_page, "Kobee Studio"), 0, wx.LEFT | wx.RIGHT, PAGE_MARGIN)
        info_root.AddSpacer(8)
        build = self.info_page.note("Version {}".format(__version__))
        info_root.Add(build, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        help_text = self.info_page.note("These pages open in your web browser.")
        info_root.Add(help_text, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, PAGE_MARGIN)
        for label, address in (
            ("Kobee Studio website…", "https://kobee.com.au/studio"),
            ("Help and guides…", "https://kobee.com.au/tutorials/kobee-studio-docs"),
            ("Report an issue…", "https://github.com/mrcpuddington/kobeestudio/issues"),
            ("Source code and contributing…", "https://github.com/mrcpuddington/kobeestudio"),
        ):
            button = ThemedActionButton(self.info_page, label, lambda url=address: wx.LaunchDefaultBrowser(url))
            info_root.Add(button, 0, wx.LEFT, PAGE_MARGIN)
            info_root.AddSpacer(6)
            info_root.Add(self.info_page.note(address), 0, wx.LEFT | wx.RIGHT, PAGE_MARGIN)
            info_root.AddSpacer(16)

    def _export_library(self, event):
        if self._preferences_from_controls() != self._saved_preferences:
            result = message_box(
                "You have unsaved application settings. Save them before creating the backup?",
                "Include unsaved settings",
                wx.YES_NO | wx.CANCEL | wx.ICON_QUESTION,
                self,
                labels=("Save and back up", "Back up saved data"),
            )
            if result == wx.CANCEL:
                return
            if result == wx.YES and not self._save_preferences():
                return
        dialog = wx.FileDialog(
            self,
            "Create Kobee Studio data backup",
            defaultFile="kobee-studio-data-backup.zip",
            wildcard="Kobee Studio data backup (*.zip)|*.zip",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        )
        try:
            if dialog.ShowModal() != wx.ID_OK:
                return
            count = export_library(self.preferences_store.root, Path(dialog.GetPath()))
            message_box("Created a backup with {} data file(s).".format(count), "Data backup created", wx.OK | wx.ICON_INFORMATION, self)
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            message_box(str(error), "Could not create data backup", wx.OK | wx.ICON_ERROR, self)
        finally:
            dialog.Destroy()

    def _import_library(self, event):
        dialog = wx.FileDialog(self, "Restore Kobee Studio data backup", wildcard="Kobee Studio data backup (*.zip)|*.zip", style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST)
        try:
            if dialog.ShowModal() != wx.ID_OK:
                return
            if message_box(
                "Restore this backup? It replaces your current Kobee Studio data, including fonts, preferences, custom SVGs, component presets, quick labels, variable templates, reusable Project Data fields, profiles, and hidden-item choices. This cannot be undone.",
                "Replace Kobee Studio data",
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
                self,
            ) != wx.YES:
                return
            count = restore_library(Path(dialog.GetPath()), self.preferences_store.root)
            self.restart_editor = True
            message_box("Restored {} data file(s). Kobee Studio will now restart to load the restored data.".format(count), "Data restored", wx.OK | wx.ICON_INFORMATION, self)
            self.EndModal(wx.ID_OK)
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            message_box(str(error), "Could not restore data backup", wx.OK | wx.ICON_ERROR, self)
        finally:
            dialog.Destroy()

    def _reset_library(self, event):
        if message_box(
            "This removes all installed fonts, custom SVGs, component presets, quick labels, variable templates, reusable Project Data fields, profiles, display preferences, recovery copies, and hidden-item choices. Bundled defaults remain. Continue?",
            "Reset Kobee Studio data",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
            self,
        ) != wx.YES:
            return
        confirm = TextPrompt(
            self,
            "Type RESET to permanently remove your custom Kobee Studio data.",
            "Confirm reset to shipped defaults",
        )
        try:
            if confirm.ShowModal() != wx.ID_OK or confirm.GetValue().strip() != "RESET":
                return
            reset_library(self.preferences_store.root)
            preferences = AppPreferences()
            self.preferences_store.save(preferences)
            self.preferences_changed(preferences)
            self.restart_editor = True
            message_box("Kobee Studio data has been reset to shipped defaults. Kobee Studio will now restart.", "Data reset", wx.OK | wx.ICON_INFORMATION, self)
            self.EndModal(wx.ID_OK)
        except OSError as error:
            message_box(str(error), "Could not reset Kobee Studio data", wx.OK | wx.ICON_ERROR, self)
        finally:
            confirm.Destroy()

    def _refresh_data_health(self):
        """Refresh only diagnostics; a scan never changes user data."""
        try:
            self._data_health_issues = scan_user_data(self.preferences_store.root)
            if self._data_health_issues:
                rows = tuple(
                    "{}  —  {}".format(issue.relative_path, issue.detail)
                    for issue in self._data_health_issues
                )
            else:
                rows = ("No malformed or untrusted Kobee data records were found.",)
            self.data_health_list.Set(rows)
            self.backup_health_button.Enable(bool(self._data_health_issues))
        except OSError as error:
            self._data_health_issues = ()
            self.data_health_list.Set(("Could not scan data: {}".format(error),))
            self.backup_health_button.Disable()

    def _backup_data_health(self):
        if not self._data_health_issues:
            return
        try:
            destination = backup_data_issues(self.preferences_store.root, self._data_health_issues)
            message_box(
                "Copied the regular files that could be read to:\n{}\n\nOriginals were not changed. You can now inspect, repair, or remove them manually.".format(destination),
                "Recovery copies created", wx.OK | wx.ICON_INFORMATION, self,
            )
        except OSError as error:
            message_box(str(error), "Could not create recovery copies", wx.OK | wx.ICON_ERROR, self)

    def _asset_store(self) -> SvgAssetStore:
        if self.scope_choice.GetStringSelection() == "This project" and self.project_asset_store is not None:
            return self.project_asset_store
        return self.global_asset_store

    def _asset_namespace(self) -> str:
        return "symbols" if self.namespace_choice.GetStringSelection() == "Icons" else "graphics"

    def _on_upload_filter_changed(self, event):
        self._refresh_uploads()
        event.Skip()

    def _refresh_uploads(self):
        if not hasattr(self, "upload_list"):
            return
        self._upload_items = self._asset_store().list(self._asset_namespace())
        self.upload_list.Set(
            tuple(item.name for item in self._upload_items),
            tuple("" if item.variant == "default" else item.variant.title() for item in self._upload_items),
        )
        if hasattr(self, "add_variant_button"):
            self.add_variant_button.Enable(self._asset_namespace() == "symbols")
        if hasattr(self, "upload_png_button"):
            # PNGs always become reusable Graphics, even if the user was
            # browsing Icons when they opened this page. Do not hide a useful
            # action behind the unrelated namespace filter.
            self.upload_png_button.Enable(True)
        self._update_upload_actions()
        self._update_asset_preview()

    def _on_upload_selection(self, event):
        self._update_upload_actions()
        self._update_asset_preview()
        event.Skip()

    def _update_asset_preview(self):
        if not hasattr(self, "asset_preview"):
            return
        index = self.upload_list.GetSelection()
        asset = self._upload_items[index] if 0 <= index < len(self._upload_items) else None
        if asset is None:
            self.asset_preview.set_message("Select an asset to preview it")
            self._set_asset_status("Select an icon or graphic from the list.")
            return
        try:
            polygons, size = render_svg(
                asset.path, 20.0, allow_strokes=self._asset_namespace() == "graphics"
            )
            self.asset_preview.set_polygons(polygons)
            self._set_asset_status(
                "{} · {} · {}\nAspect ratio preserved in this preview.".format(
                    asset.name, asset.variant, asset.scope
                )
            )
        except (OSError, ValueError) as error:
            self.asset_preview.set_message("Preview unavailable")
            self._set_asset_status("Could not preview this asset: {}".format(error))

    def _set_asset_status(self, message):
        set_wrapped_label(self.asset_preview_status, message, 200)
        self.asset_preview_status.GetParent().Layout()
        self.upload_page.Layout()

    def _update_upload_actions(self):
        if not hasattr(self, "edit_png_button"):
            return
        index = self.upload_list.GetSelection()
        asset = self._upload_items[index] if 0 <= index < len(self._upload_items) else None
        self.add_variant_button.Enable(asset is not None and self._asset_namespace() == "symbols")
        self.delete_upload_button.Enable(asset is not None)
        self.edit_png_button.Enable(
            asset is not None and self._asset_namespace() == "graphics"
            and self._asset_store().traced_png_details(asset) is not None
        )

    def _upload_svg(self, event):
        picker = wx.FileDialog(
            self,
            "Upload an SVG",
            wildcard="SVG files (*.svg)|*.svg",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        )
        try:
            if picker.ShowModal() != wx.ID_OK:
                return
            source = Path(picker.GetPath())
        finally:
            picker.Destroy()
        if self._asset_namespace() == "symbols":
            details = SymbolUploadDetailsDialog(
                self,
                title="Upload a symbol",
                name=source.stem.replace("_", " ").title(),
            )
            try:
                if details.ShowModal() != wx.ID_OK:
                    return
                name, category, variant = details.values()
                self._asset_store().upload(source, "symbols", name, category=category, variant=variant)
                self._refresh_uploads()
            except (OSError, ValueError) as error:
                message_box(str(error), "Could not upload SVG", wx.OK | wx.ICON_ERROR, self)
            finally:
                details.Destroy()
            return
        name_prompt = TextPrompt(self, "Display name", "Upload SVG", source.stem.replace("_", " ").title())
        try:
            if name_prompt.ShowModal() != wx.ID_OK:
                return
            self._asset_store().upload(source, self._asset_namespace(), name_prompt.GetValue())
            self._refresh_uploads()
        except (OSError, ValueError) as error:
            message_box(str(error), "Could not upload SVG", wx.OK | wx.ICON_ERROR, self)
        finally:
            name_prompt.Destroy()

    def _upload_png(self, event):
        if self._asset_namespace() != "graphics":
            self.namespace_choice.SetStringSelection("Graphics")
            self._refresh_uploads()
        picker = wx.FileDialog(self, "Choose a PNG to convert", wildcard="PNG files (*.png)|*.png", style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST)
        try:
            if picker.ShowModal() != wx.ID_OK: return
            source = Path(picker.GetPath())
        finally: picker.Destroy()
        converter = PngTraceDialog(self, source)
        try:
            if converter.ShowModal() != wx.ID_OK or converter.result is None: return
            result = converter.result
        finally: converter.Destroy()
        name_prompt = TextPrompt(self, "Display name", "Save converted graphic", source.stem.replace("_", " ").title())
        try:
            if name_prompt.ShowModal() != wx.ID_OK: return
            from dataclasses import asdict
            self._asset_store().upload_traced_png(source, result.svg, name_prompt.GetValue(), asdict(result.settings))
            self._refresh_uploads(); self.restart_editor = True
        except (OSError, RuntimeError, ValueError) as error:
            message_box(str(error), "Could not convert PNG", wx.OK | wx.ICON_ERROR, self)
        finally: name_prompt.Destroy()

    def _edit_png_trace(self, event):
        index = self.upload_list.GetSelection()
        if not 0 <= index < len(self._upload_items):
            return
        asset = self._upload_items[index]
        details = self._asset_store().traced_png_details(asset)
        if details is None:
            message_box("The selected graphic was not created from a retained PNG.", "PNG trace", wx.OK | wx.ICON_INFORMATION, self)
            return
        source, raw_settings = details
        try:
            settings = RasterTraceSettings(**dict(raw_settings))
        except (TypeError, ValueError) as error:
            message_box(str(error), "Could not reopen PNG trace", wx.OK | wx.ICON_ERROR, self)
            return
        converter = PngTraceDialog(self, source, settings)
        try:
            if converter.ShowModal() != wx.ID_OK or converter.result is None:
                return
            from dataclasses import asdict
            self._asset_store().update_traced_png(asset, converter.result.svg, asdict(converter.result.settings))
            self._refresh_uploads()
            for row, item in enumerate(self._upload_items):
                if item.asset_id == asset.asset_id:
                    self.upload_list.SetSelection(row)
                    break
            self.restart_editor = True
            self._update_upload_actions()
        except (OSError, RuntimeError, ValueError) as error:
            message_box(str(error), "Could not update PNG trace", wx.OK | wx.ICON_ERROR, self)
        finally:
            converter.Destroy()

    def _upload_variant(self, event):
        selection = self.upload_list.GetSelection()
        if self._asset_namespace() != "symbols" or selection < 0 or selection >= len(self._upload_items):
            message_box(
                "Select an existing symbol family before adding a variant.",
                "Add symbol variant",
                wx.OK | wx.ICON_INFORMATION,
                self,
            )
            return
        family = self._upload_items[selection]
        picker = wx.FileDialog(
            self,
            "Upload a symbol variant",
            wildcard="SVG files (*.svg)|*.svg",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        )
        try:
            if picker.ShowModal() != wx.ID_OK:
                return
            source = Path(picker.GetPath())
        finally:
            picker.Destroy()
        details = SymbolUploadDetailsDialog(
            self,
            title="Add a symbol variant",
            name=family.name,
            category=family.category,
            variant="rounded",
            existing_family=True,
        )
        try:
            if details.ShowModal() != wx.ID_OK:
                return
            _name, _category, variant = details.values()
            self._asset_store().upload(
                source,
                "symbols",
                family.name,
                category=family.category,
                slug=family.slug,
                variant=variant,
                asset_id=family.asset_id,
            )
            self._refresh_uploads()
        except (OSError, ValueError) as error:
            message_box(str(error), "Could not add symbol variant", wx.OK | wx.ICON_ERROR, self)
        finally:
            details.Destroy()

    def _delete_upload(self, event):
        selection = self.upload_list.GetSelection()
        if selection < 0 or selection >= len(self._upload_items):
            return
        item = self._upload_items[selection]
        answer = message_box(
            "Delete “{}” ({})? Existing placed artwork will remain, but it cannot be regenerated after this asset is removed.".format(item.name, item.variant),
            "Delete uploaded SVG",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
            self,
        )
        if answer != wx.YES:
            return
        try:
            self._asset_store().delete(self._asset_namespace(), item.asset_id, item.variant)
            self._refresh_uploads()
        except OSError as error:
            message_box(str(error), "Could not delete SVG", wx.OK | wx.ICON_ERROR, self)

    def _preferences_from_controls(self):
        appearance = {
            "Follow system": "system",
            "Light": "light",
            "Dark": "dark",
        }[self.appearance_choice.GetStringSelection()]
        return AppPreferences(
            appearance=appearance,
            measurement_unit=self._measurement_unit(),
            hidden_symbol_ids=tuple(self._hidden_symbol_ids),
            hidden_label_ids=tuple(self._hidden_label_ids),
            favourite_font_names=tuple(self._favourite_font_names),
            enabled_system_font_names=tuple(self._enabled_system_font_names),
        )

    def _save_preferences(self):
        preferences = self._preferences_from_controls()
        try:
            self.preferences_store.save(preferences)
            self.preferences_changed(preferences)
        except (OSError, ValueError) as error:
            message_box(str(error), "Could not save settings", wx.OK | wx.ICON_ERROR, self)
            return False
        self._saved_preferences = preferences
        return True

    def _on_ok(self, event=None):
        if not self._save_preferences():
            return
        try:
            save_project_data = getattr(self.project_data_page, "save", None)
            if save_project_data is not None:
                save_project_data()
        except (OSError, ValueError) as error:
            message_box(str(error), "Could not save Project Data settings", wx.OK | wx.ICON_ERROR, self)
            return
        self.EndModal(wx.ID_OK)
