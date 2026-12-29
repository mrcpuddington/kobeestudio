"""Kobee Studio's design tokens and light/dark appearance detection."""

from __future__ import annotations

import os
import sys
from typing import Any, Mapping, Optional


_appearance_preference = "system"

# One source for every colour in the app. The values follow kobee.com.au:
# neutral greys, square controls, and blue used only as an accent.
_LIGHT = {
    "window": (231, 231, 231),
    "panel": (239, 239, 239),
    "field": (248, 248, 248),
    "hover": (255, 255, 255),
    "line": (198, 201, 198),
    "edge": (139, 144, 140),
    "text": (38, 40, 39),
    "muted": (82, 88, 84),
    "disabled": (106, 112, 108),
    "accent": (43, 80, 224),
    "selected": (38, 40, 39),
    "on_selected": (255, 255, 255),
    "grid": (226, 226, 226),
    "error": (180, 45, 35),
}
_DARK = {
    "window": (27, 29, 28),
    "panel": (35, 37, 36),
    "field": (44, 47, 45),
    "hover": (54, 58, 55),
    "line": (59, 63, 60),
    "edge": (116, 122, 118),
    "text": (238, 239, 238),
    "muted": (171, 177, 172),
    "disabled": (146, 152, 147),
    "accent": (157, 177, 255),
    "selected": (238, 239, 238),
    "on_selected": (27, 29, 28),
    "grid": (32, 34, 33),
    "error": (255, 150, 138),
}
_SHARED = {
    # The preview is dark in both appearances, so white artwork stands out.
    "board": (18, 20, 19),
    "board_grid": (26, 28, 27),
    "board_edge": (136, 137, 137),
    "mark": (157, 177, 255),
    "button": (49, 91, 250),
    "button_hover": (32, 70, 218),
    "on_button": (255, 255, 255),
    "on_board": (255, 255, 255),
    "board_error": (255, 196, 188),
    "silk": (255, 255, 255),
    "copper": (240, 160, 106),
    "mask": (168, 213, 181),
}


def design_tokens(dark: bool) -> dict:
    """Return the app's named colours as RGB tuples."""
    return {**_SHARED, **(_DARK if dark else _LIGHT)}


def design_colours(wx_module: Any) -> dict:
    """Return the current appearance's colours as ``wx.Colour`` values."""
    tokens = design_tokens(is_dark_mode(wx_module))
    return {name: wx_module.Colour(*value) for name, value in tokens.items()}


def ui_font(wx_module: Any, scale: float = 1.0, weight: str = "normal") -> Any:
    """Return the interface font at ``scale`` times the platform's own size."""
    # Controls use NORMAL_FONT; the "default GUI" font is smaller on macOS.
    font = wx_module.Font(wx_module.NORMAL_FONT)
    font.SetFractionalPointSize(font.GetFractionalPointSize() * scale)
    font.SetWeight({
        "normal": wx_module.FONTWEIGHT_NORMAL,
        "medium": wx_module.FONTWEIGHT_MEDIUM,
        "semibold": wx_module.FONTWEIGHT_SEMIBOLD,
    }[weight])
    return font


def set_appearance_preference(value: str) -> None:
    global _appearance_preference
    value = str(value).strip().lower()
    if value not in ("system", "light", "dark"):
        raise ValueError("Appearance must be system, light, or dark")
    _appearance_preference = value


def _windows_apps_use_light_theme() -> Optional[bool]:
    """Read the Windows application-theme preference used by desktop apps."""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return bool(int(value))
    except (ImportError, OSError, TypeError, ValueError):
        return None


def is_dark_mode(
    wx_module: Optional[Any] = None,
    *,
    platform_name: Optional[str] = None,
    environment: Optional[Mapping[str, str]] = None,
    windows_apps_use_light: Optional[bool] = None,
    appearance: Optional[str] = None,
) -> bool:
    """Return the same OS-level dark preference KiCad uses for its UI chrome.

    Kobee Studio's IPC editor is a separate process, so wx can occasionally
    miss the Windows application-theme value.  Reading that preference first
    on Windows keeps the plugin visually aligned with KiCad.  wx remains the
    authoritative source on macOS and the normal source on Linux.
    """
    appearance = str(appearance or _appearance_preference).strip().lower()
    if appearance == "dark":
        return True
    if appearance == "light":
        return False
    if appearance != "system":
        raise ValueError("Appearance must be system, light, or dark")
    platform_name = platform_name or sys.platform
    environment = environment if environment is not None else os.environ

    if platform_name.startswith("win"):
        use_light = (
            windows_apps_use_light
            if windows_apps_use_light is not None
            else _windows_apps_use_light_theme()
        )
        if use_light is not None:
            return not use_light

    if wx_module is not None:
        try:
            return bool(wx_module.SystemSettings.GetAppearance().IsDark())
        except (AttributeError, RuntimeError):
            pass

    if platform_name.startswith("linux"):
        gtk_theme = str(environment.get("GTK_THEME", "")).lower()
        if gtk_theme:
            return "dark" in gtk_theme

    return False


def mono_font(wx_module: Any) -> Any:
    """Fixed-width face for versions and variable names."""
    info = wx_module.FontInfo(max(8, round(wx_module.NORMAL_FONT.GetPointSize() * 0.9)))
    for face in ("Menlo", "Consolas", "DejaVu Sans Mono"):
        if wx_module.FontEnumerator.IsValidFacename(face):
            return wx_module.Font(info.FaceName(face))
    return wx_module.Font(info.Family(wx_module.FONTFAMILY_TELETYPE))


def _cocoa():
    """Return ``send(target, selector, *arguments, kind=...)`` for macOS messages."""
    import ctypes

    objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]

    def send(target, selector, *arguments, kind=ctypes.c_void_p):
        if isinstance(target, bytes):
            target = objc.objc_getClass(target)
        call = ctypes.CFUNCTYPE(
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, *(kind for _item in arguments)
        )(ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value)
        return call(target, objc.sel_registerName(selector), *arguments)

    def responds(target, selector):
        answer = send(target, b"respondsToSelector:", objc.sel_registerName(selector))
        return bool((answer or 0) & 0xFF)

    send.responds = responds
    return send


def _match_windows_appearance(wx_module: Any) -> None:
    """Let Windows draw this process's menus and scrollbars in the chosen look.

    Windows offers this only by number, from version 1903 on. Its own programs
    use the same calls. An older version keeps its light menus.
    """
    try:
        import ctypes

        if sys.getwindowsversion().build < 18362:
            return
        uxtheme = ctypes.WinDLL("uxtheme")
        set_preferred_app_mode, flush_menu_themes = uxtheme[135], uxtheme[136]
        set_preferred_app_mode(2 if is_dark_mode(wx_module) else 3)  # force dark, force light
        flush_menu_themes()
    except (AttributeError, OSError, TypeError, ValueError):
        return


def match_scrollbars(window: Any, wx_module: Any) -> None:
    """Draw a window's own scrollbar in the current look on Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        dark = is_dark_mode(wx_module)
        handle = ctypes.c_void_p(int(window.GetHandle()))
        if sys.getwindowsversion().build >= 18362:
            ctypes.WinDLL("uxtheme")[133](handle, bool(dark))  # allow dark mode for this window
        ctypes.windll.uxtheme.SetWindowTheme(
            handle, ctypes.c_wchar_p("DarkMode_Explorer" if dark else "Explorer"), None)
    except (AttributeError, OSError, TypeError, ValueError):
        return


def match_native_appearance(wx_module: Any) -> None:
    """Give the system's scrollbars, menus and hint text the chosen light or dark look.

    Without this they follow the system setting, so a light Kobee Studio on a
    dark Mac shows dark scrollbars and nearly invisible hints. wx 4.2 has no
    call for it, so this asks Cocoa directly and changes only this process.
    """
    if sys.platform == "win32":
        _match_windows_appearance(wx_module)
        return
    if sys.platform != "darwin" or wx_module.GetApp() is None:
        return
    try:
        import ctypes

        send = _cocoa()
        appearance = None
        if _appearance_preference != "system":
            name = b"NSAppearanceNameDarkAqua" if _appearance_preference == "dark" else b"NSAppearanceNameAqua"
            text = send(b"NSString", b"stringWithUTF8String:", name, kind=ctypes.c_char_p)
            appearance = send(b"NSAppearance", b"appearanceNamed:", text)
        send(send(b"NSApplication", b"sharedApplication"), b"setAppearance:", appearance)
    except (AttributeError, OSError, TypeError, ValueError):
        # Purely cosmetic: keep the system look if Cocoa cannot be reached.
        return


def clear_native_background(control: Any) -> None:
    """Let the painted field show through a macOS text control.

    macOS tints a dark text background, which leaves a lighter box inside the
    field, so the control draws only its text.
    """
    if sys.platform != "darwin":
        return
    try:
        import ctypes

        send = _cocoa()
        views = [int(control.GetHandle())]
        if send.responds(views[0], b"documentView"):
            views.append(send(views[0], b"documentView"))
        for view in views:
            if view and send.responds(view, b"setDrawsBackground:"):
                send(view, b"setDrawsBackground:", False, kind=ctypes.c_bool)
    except (AttributeError, OSError, TypeError, ValueError):
        return


def keep_text_in_view(editor: Any, wx_module: Any) -> None:
    """Stop a multi-line text box from opening with its text out of view on Linux.

    A page is laid out from zero size. GTK scrolls the box while it is that
    small and keeps the scroll afterwards, so the box looks empty.
    """
    if not sys.platform.startswith("linux"):
        return
    collapsed = True

    def check(remaining):
        if not editor or editor.IsBeingDeleted():
            return
        if not editor.IsFrozen():  # GTK detaches the text meanwhile
            caret = editor.GetInsertionPoint()
            place = editor.PositionToCoords(caret)
            if place is not None and (place.x < 0 or place.y < 0):
                editor.ShowPosition(caret)
        if remaining:
            wx_module.CallLater(100, check, remaining - 1)

    def on_size(event):
        nonlocal collapsed
        size = event.GetSize()
        event.Skip()
        if size.width < 20 or size.height < 20:
            collapsed = True
        elif collapsed:
            collapsed = False
            # GTK scrolls at some point after the box gets its size, later on
            # a busy computer.
            check(15)

    editor.Bind(wx_module.EVT_SIZE, on_size)


def apply_native_theme(root: Any, wx_module: Any, palette: Mapping[str, Any]) -> None:
    """Apply readable colours to native controls in the standalone IPC app."""
    text_colour = palette["text"]
    field_colour = palette.get("active", palette.get("surface"))
    control_types = [
        wx_module.TextCtrl,
        wx_module.SearchCtrl,
        wx_module.Choice,
        wx_module.SpinCtrl,
        wx_module.SpinCtrlDouble,
    ]
    list_types = tuple(
        item for item in (
            getattr(wx_module, "ListCtrl", None),
            getattr(wx_module, "ListBox", None),
            getattr(wx_module, "CheckListBox", None),
        ) if item is not None
    )
    combo_box = getattr(wx_module, "ComboBox", None)
    if combo_box is not None:
        control_types.append(combo_box)
    control_types = tuple(control_types)
    static_box = getattr(wx_module, "StaticBox", None)

    for child in root.GetChildren():
        if isinstance(child, wx_module.ScrolledWindow) or (
                isinstance(child, wx_module.TextCtrl) and child.IsMultiLine()):
            match_scrollbars(child, wx_module)
        try:
            if getattr(child, "keep_colour", False):
                pass
            elif isinstance(child, wx_module.StaticText):
                child.SetForegroundColour(text_colour)
            elif static_box is not None and isinstance(child, static_box):
                child.SetForegroundColour(text_colour)
                child.SetBackgroundColour(palette.get("surface", root.GetBackgroundColour()))
                child.Refresh(False)
            elif isinstance(child, control_types):
                # Cocoa can ignore inherited colours for editable native
                # controls. Setting both the local and own colour paths makes
                # dark fields reliable on macOS while retaining the normal
                # platform fallback where a port rejects explicit colouring.
                if hasattr(child, "SetOwnForegroundColour"):
                    child.SetOwnForegroundColour(text_colour)
                child.SetForegroundColour(text_colour)
                if field_colour is not None:
                    if hasattr(child, "SetOwnBackgroundColour"):
                        child.SetOwnBackgroundColour(field_colour)
                    child.SetBackgroundColour(field_colour)
                child.Refresh(False)
            elif list_types and isinstance(child, list_types):
                if hasattr(child, "SetOwnForegroundColour"):
                    child.SetOwnForegroundColour(text_colour)
                child.SetForegroundColour(text_colour)
                if field_colour is not None:
                    if hasattr(child, "SetOwnBackgroundColour"):
                        child.SetOwnBackgroundColour(field_colour)
                    child.SetBackgroundColour(field_colour)
                child.Refresh(False)
            elif isinstance(child, (wx_module.CheckBox, wx_module.RadioButton)):
                child.SetForegroundColour(text_colour)
        except (AttributeError, RuntimeError):
            # Some native controls reject explicit colours on particular wx
            # ports. Their system theme remains a safe fallback.
            pass
        apply_native_theme(child, wx_module, palette)
