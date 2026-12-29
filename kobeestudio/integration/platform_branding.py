"""Native process and window branding for the external IPC editor."""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys
from pathlib import Path
from typing import Any, Optional


APP_NAME = "Kobee Studio"
APP_VENDOR = "Kobee"
APP_USER_MODEL_ID = "com.github.mrcpuddington.kobeestudio"


def configure_process_identity(
    platform_name: Optional[str] = None,
    shell32: Optional[Any] = None,
) -> bool:
    """Give the Windows host process a stable taskbar identity before UI exists."""
    platform_name = platform_name or sys.platform
    if not platform_name.startswith("win"):
        return False

    try:
        shell32 = shell32 or ctypes.windll.shell32
        setter = shell32.SetCurrentProcessExplicitAppUserModelID
        if hasattr(setter, "argtypes"):
            setter.argtypes = [ctypes.c_wchar_p]
            setter.restype = ctypes.c_long
        result = setter(APP_USER_MODEL_ID)
        return result == 0
    except (AttributeError, OSError):
        return False


def configure_display_scaling(
    platform_name: Optional[str] = None,
    user32: Optional[Any] = None,
) -> bool:
    """Keep text sharp when Windows scales the display above 100%.

    KiCad's Python does not declare any scaling support, so Windows would
    enlarge a picture of the finished window. The GDI-scaled mode draws text
    and lines again at the real size while the layout keeps its 96 DPI units.
    It must be chosen before the process creates a window.
    """
    platform_name = platform_name or sys.platform
    if not platform_name.startswith("win"):
        return False

    unaware_gdi_scaled = ctypes.c_void_p(-5)
    try:
        user32 = user32 or ctypes.windll.user32
        setter = user32.SetProcessDpiAwarenessContext
        if hasattr(setter, "argtypes"):
            setter.argtypes = [ctypes.c_void_p]
            setter.restype = ctypes.c_int
        return bool(setter(unaware_gdi_scaled))
    except (AttributeError, OSError):
        return False


def configure_application_branding(
    app: Any,
    icon_path: Path,
    platform_name: Optional[str] = None,
) -> bool:
    """Set application metadata and, on macOS, replace the Python Dock icon."""
    app.SetAppName(APP_NAME)
    app.SetVendorName(APP_VENDOR)
    if hasattr(app, "SetAppDisplayName"):
        app.SetAppDisplayName(APP_NAME)

    platform_name = platform_name or sys.platform
    if platform_name == "darwin":
        return _set_macos_application_icon(icon_path)
    return True


def configure_window_branding(window: Any, icon_path: Path, wx_module: Any) -> bool:
    """Apply the Kobee icon to the top-level wx window and Windows taskbar."""
    if all(
        hasattr(wx_module, name)
        for name in ("Image", "Bitmap", "Icon", "IconBundle")
    ) and hasattr(window, "SetIcons"):
        try:
            source = wx_module.Image(str(icon_path), wx_module.BITMAP_TYPE_PNG)
            if not source.IsOk():
                return False
            bundle = wx_module.IconBundle()
            for size in (16, 24, 32, 48, 64, 128, 256):
                image = source.Copy()
                image.Rescale(size, size, wx_module.IMAGE_QUALITY_HIGH)
                icon = wx_module.Icon()
                icon.CopyFromBitmap(wx_module.Bitmap(image))
                bundle.AddIcon(icon)
            window.SetIcons(bundle)
            return True
        except (AttributeError, OSError, TypeError):
            # Older wx builds can lack one of the image conversion methods.
            # Their single-icon path is still better than leaving Python's icon.
            pass
    try:
        icon = wx_module.Icon(str(icon_path), wx_module.BITMAP_TYPE_PNG)
        if not icon.IsOk():
            return False
        window.SetIcon(icon)
        return True
    except (AttributeError, OSError):
        return False


def allow_foreground(process_id: int) -> bool:
    """Let another Kobee process bring its window to the front on Windows.

    Windows only lets the program the user just clicked do this. The toolbar
    click starts a new process, so it hands that right to the open window.
    """
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.user32.AllowSetForegroundWindow(ctypes.c_ulong(int(process_id))))
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def _focus_x11_window(handle: int) -> bool:
    """Focus an X11 window as of now.

    A desktop ignores a request dated before the last click in another
    program, which is how a window that opens without a click is dated.
    """
    try:
        gdk = ctypes.CDLL("libgdk-3.so.0")
        gdk.gdk_display_get_default.restype = ctypes.c_void_p
        gdk.gdk_display_get_name.argtypes = [ctypes.c_void_p]
        gdk.gdk_display_get_name.restype = ctypes.c_char_p
        display = gdk.gdk_display_get_default()
        if not handle or not display or (gdk.gdk_display_get_name(display) or b"").startswith(b"wayland"):
            return False
        gdk.gdk_x11_window_lookup_for_display.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        gdk.gdk_x11_window_lookup_for_display.restype = ctypes.c_void_p
        window = gdk.gdk_x11_window_lookup_for_display(display, int(handle))
        if not window:
            return False
        gdk.gdk_x11_get_server_time.argtypes = [ctypes.c_void_p]
        gdk.gdk_x11_get_server_time.restype = ctypes.c_uint32
        gdk.gdk_window_focus.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        gdk.gdk_window_focus.restype = None
        gdk.gdk_window_focus(window, gdk.gdk_x11_get_server_time(window))
        return True
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def raise_window(handle: int) -> bool:
    """Bring one of this process's windows in front of KiCad.

    Without the foreground right Windows only flashes the taskbar button.
    Making the window topmost for a moment puts it in front even then, and it
    does not stay above other programs afterwards.
    """
    if sys.platform.startswith("linux"):
        return _focus_x11_window(handle)
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        window = ctypes.c_void_p(int(handle))
        keep_place = 0x0001 | 0x0002 | 0x0010  # no size, no move, no activate
        for position in (-1, -2):  # topmost, then normal again
            user32.SetWindowPos(window, ctypes.c_void_p(position), 0, 0, 0, 0, keep_place)
        user32.SetForegroundWindow(window)
        # The window is in front either way, so its taskbar button need not
        # keep flashing for attention.
        user32.FlashWindow(window, False)
        return True
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def activate_application(platform_name: Optional[str] = None) -> bool:
    """Ask the OS to foreground Kobee's existing GUI process.

    ``wx.Window.Raise`` only reorders windows within the current application
    on macOS. A second KiCad toolbar click arrives in a different helper
    process, so explicitly activate the original process before raising its
    dialog through the singleton callback.
    """
    platform_name = platform_name or sys.platform
    if platform_name != "darwin":
        return False
    try:
        appkit_path = ctypes.util.find_library("AppKit")
        if not appkit_path:
            return False
        ctypes.CDLL(appkit_path, mode=ctypes.RTLD_GLOBAL)
        objc = ctypes.CDLL(ctypes.util.find_library("objc") or "/usr/lib/libobjc.A.dylib")

        objc_get_class = objc.objc_getClass
        objc_get_class.argtypes = [ctypes.c_char_p]
        objc_get_class.restype = ctypes.c_void_p
        selector = objc.sel_registerName
        selector.argtypes = [ctypes.c_char_p]
        selector.restype = ctypes.c_void_p
        # objc_msgSend is variadic. Calling one untyped ctypes function with
        # both id-returning and BOOL-argument selectors is unsafe on Apple
        # Silicon (and can silently terminate the IPC helper). Give each
        # selector signature its own callable instead.
        message_id = ctypes.CFUNCTYPE(
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
        )(("objc_msgSend", objc))
        message_bool = ctypes.CFUNCTYPE(
            None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool
        )(("objc_msgSend", objc))

        application = int(
            message_id(
                ctypes.c_void_p(objc_get_class(b"NSApplication")),
                ctypes.c_void_p(selector(b"sharedApplication")),
            )
            or 0
        )
        if not application:
            return False
        message_bool(
            ctypes.c_void_p(application),
            ctypes.c_void_p(selector(b"activateIgnoringOtherApps:")),
            True,
        )
        return True
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def _set_macos_application_icon(icon_path: Path) -> bool:
    """Set NSApplication's Dock icon without adding a PyObjC dependency."""
    if not icon_path.is_file():
        return False

    try:
        appkit_path = ctypes.util.find_library("AppKit")
        objc_path = ctypes.util.find_library("objc")
        if not appkit_path or not objc_path:
            return False

        ctypes.CDLL(appkit_path, mode=ctypes.RTLD_GLOBAL)
        objc = ctypes.CDLL(objc_path)

        objc_get_class = objc.objc_getClass
        objc_get_class.argtypes = [ctypes.c_char_p]
        objc_get_class.restype = ctypes.c_void_p

        selector = objc.sel_registerName
        selector.argtypes = [ctypes.c_char_p]
        selector.restype = ctypes.c_void_p

        send = objc.objc_msgSend
        send.restype = ctypes.c_void_p

        def message(receiver: int, name: bytes, *arguments: Any) -> int:
            return int(
                send(
                    ctypes.c_void_p(receiver),
                    ctypes.c_void_p(selector(name)),
                    *arguments,
                )
                or 0
            )

        application = message(objc_get_class(b"NSApplication"), b"sharedApplication")
        ns_string = message(objc_get_class(b"NSString"), b"alloc")
        ns_string = message(
            ns_string,
            b"initWithUTF8String:",
            ctypes.c_char_p(os.fsencode(str(icon_path))),
        )
        image = message(objc_get_class(b"NSImage"), b"alloc")
        image = message(
            image,
            b"initWithContentsOfFile:",
            ctypes.c_void_p(ns_string),
        )
        if not application or not image:
            return False

        message(application, b"setApplicationIconImage:", ctypes.c_void_p(image))
        return True
    except (AttributeError, OSError, TypeError, ValueError):
        return False
