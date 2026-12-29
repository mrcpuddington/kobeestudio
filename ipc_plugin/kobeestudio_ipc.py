"""Kobee Studio IPC action entry point.

KiCad launches this file from the PCM package in an isolated Python
environment and provides KICAD_API_SOCKET and KICAD_API_TOKEN.
"""

from __future__ import annotations

import os
import shutil
import site
import subprocess
import sys
import sysconfig
import traceback
from pathlib import Path


PLUGIN_ROOT = Path(__file__).resolve().parent
SOURCE_ROOT = PLUGIN_ROOT.parent
if (SOURCE_ROOT / "kobeestudio").is_dir() and str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))


def _base_site_packages() -> list[str]:
    """Return candidate base-interpreter site/dist-packages paths outside a venv."""
    candidates: list[str] = []
    prefixes = [prefix for prefix in dict.fromkeys((sys.base_prefix, sys.base_exec_prefix)) if prefix]
    if hasattr(site, "getsitepackages"):
        try:
            candidates.extend(site.getsitepackages(prefixes))
        except Exception:
            pass
    for prefix in prefixes:
        for scheme_key in ("platlib", "purelib"):
            try:
                path = sysconfig.get_path(scheme_key, vars={"base": prefix, "platbase": prefix})
            except Exception:
                path = None
            if path:
                candidates.append(path)
    if sys.platform.startswith("linux"):
        major_minor = f"python{sys.version_info.major}.{sys.version_info.minor}"
        candidates.extend(
            [
                "/usr/lib/python3/dist-packages",
                "/usr/local/lib/python3/dist-packages",
                f"/usr/lib/{major_minor}/site-packages",
                f"/usr/lib64/{major_minor}/site-packages",
            ]
        )
    seen = set(sys.path)
    result: list[str] = []
    for candidate in candidates:
        if candidate and candidate not in seen and os.path.isdir(candidate):
            seen.add(candidate)
            result.append(candidate)
    return result


def _report_missing_wx(message: str) -> None:
    print(message, file=sys.stderr, flush=True)
    if sys.platform == "darwin":
        # The message travels as an argument, never as script source.
        subprocess.run(
            ["/usr/bin/osascript", "-e", "on run argv",
             "-e", 'display alert "Kobee Studio" message (item 1 of argv) as critical',
             "-e", "end run", message],
            check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "Kobee Studio", 0x10)
        return
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror("Kobee Studio IPC", message)
        root.destroy()
        return
    except Exception:
        pass
    for cmd in (
        ["zenity", "--error", "--title=Kobee Studio IPC", "--text=" + message],
        ["kdialog", "--error", message, "--title", "Kobee Studio IPC"],
    ):
        exe = shutil.which(cmd[0])
        if exe:
            try:
                subprocess.run([exe, *cmd[1:]], check=False)
                return
            except Exception:
                pass


def _ensure_wx():
    """Import wx, falling back to base-interpreter packages when KiCad's venv omits them."""
    try:
        import wx as wx_mod
        return wx_mod
    except ModuleNotFoundError as original_error:
        if sys.prefix != sys.base_prefix:
            # Append (never prepend) so venv-installed packages like kicad-python keep priority.
            for path in _base_site_packages():
                sys.path.append(path)
            try:
                import wx as wx_mod
                return wx_mod
            except ModuleNotFoundError:
                pass
        hint = (
            "Kobee Studio requires wxPython (on Debian/Ubuntu: install python3-wxgtk4.0 "
            "and recreate the plugin Python environment if needed)."
            if sys.platform.startswith("linux")
            else "Kobee Studio requires wxPython. In KiCad Preferences, open Plugins, "
            "check the Python interpreter, then recreate the Kobee Studio environment."
        )
        _report_missing_wx(f"Kobee Studio could not load wxPython: {original_error}\n\n{hint}")
        raise


wx = _ensure_wx()

from kobeestudio.core.data_paths import copy_older_linux_data, user_config_root
from kobeestudio.core.legacy_adapter import build_footprint_payload
from kobeestudio.core.text_geometry import TextGeometry
from kobeestudio.integration.ipc_artwork import ArtworkMissingError, IpcArtworkPlacement
from kobeestudio.integration.ipc_session import IpcSession, unique_client_name
from kobeestudio.integration.platform_branding import (
    activate_application,
    raise_window,
    configure_application_branding,
    configure_display_scaling,
    configure_process_identity,
    configure_window_branding,
)
if os.environ.get("KOBEE_USE_LEGACY_EDITOR"):
    from kobeestudio.ui.main_dialog import MainDialog
else:
    from kobeestudio.ui.editor_v2 import MainDialog
from kobeestudio.ui.dialogs import message_box
from kobeestudio.ui.single_instance import StudioWindowSingleton

BRAND_ICON = next(
    (
        path
        for path in (
            PLUGIN_ROOT / "kobeestudio" / "resources" / "kobee-studio-platform-icon.png",
            SOURCE_ROOT / "kobeestudio" / "resources" / "kobee-studio-platform-icon.png",
            PLUGIN_ROOT / "kobeestudio" / "resources" / "kobee-studio-app-icon.png",
            SOURCE_ROOT / "kobeestudio" / "resources" / "kobee-studio-app-icon.png",
            PLUGIN_ROOT / "kobeestudio" / "resources" / "kobee-studio-icon.png",
            SOURCE_ROOT / "kobeestudio" / "resources" / "kobee-studio-icon.png",
        )
        if path.is_file()
    ),
    PLUGIN_ROOT / "kobee-toolbar-48.png",
)


def _trace(message: str) -> None:
    if os.environ.get("KOBEE_STARTUP_TRACE"):
        print("Kobee startup: {}".format(message), file=sys.stderr, flush=True)


ERROR_LOG_LIMIT = 512 * 1024


def _write_errors_to_file(config_dir: Path) -> None:
    """Send this process's output to a log file instead of KiCad's pipe.

    KiCad reads the pipe only after Kobee Studio closes. Once a few error
    reports fill it, the next write waits forever and the editor freezes.
    """
    if os.environ.get("KOBEE_STARTUP_TRACE"):
        return
    path = config_dir / "kobeestudio-errors.log"
    try:
        if path.is_file() and path.stat().st_size > ERROR_LOG_LIMIT:
            path.replace(path.with_suffix(".old.log"))
    except OSError:
        pass  # Another Kobee Studio still has it open; add to it instead.
    try:
        log = open(path, "a", encoding="utf-8", errors="backslashreplace", buffering=1)
    except OSError:
        log = open(os.devnull, "w", encoding="utf-8")
    sys.stdout = sys.stderr = log
    for descriptor in (1, 2):  # libraries write here without using Python
        try:
            os.dup2(log.fileno(), descriptor)
        except OSError:
            pass


def _leave_plugin_folder() -> None:
    """Make Linux file windows open in the home folder.

    KiCad starts plugins inside their installed folder and GTK file windows
    open in the current one. KiCad deletes that folder on every update, along
    with any backup saved there.
    """
    if sys.platform.startswith("linux"):
        try:
            os.chdir(Path.home())
        except OSError:
            pass


def main(startup_action=None) -> int:
    """Open the existing editor and place its artwork through KiCad IPC."""
    _leave_plugin_folder()
    configure_process_identity()
    configure_display_scaling()
    app = wx.App(False)
    # KiCad does not read this process's error output while it runs. Enough wx
    # debug messages would fill the pipe and freeze the editor.
    wx.Log.SetLogLevel(wx.LOG_Info)
    _trace("wx app created")
    configure_application_branding(app, BRAND_ICON)
    session = None
    singleton = None
    try:
        config_dir = user_config_root(wx_config_dir=wx.StandardPaths.Get().GetUserConfigDir())
        config_dir.mkdir(parents=True, exist_ok=True)
        _write_errors_to_file(config_dir)
        singleton = StudioWindowSingleton(config_dir)
        if not singleton.acquire_or_activate():
            _trace("existing Studio window focused")
            return 0
        try:
            copy_older_linux_data(config_dir)
        except OSError as error:
            print("Could not copy the older saved items: {}".format(error), file=sys.stderr)
        session = IpcSession.connect(client_name=unique_client_name())
        _trace("IPC connected")
        placement = IpcArtworkPlacement(session)
        pending_move = None

        def place(dialog, buzzard):
            try:
                place_artwork(dialog, buzzard)
            except ArtworkMissingError:
                if message_box(
                    "The original artwork is no longer on the board.\n\nPlace this design as new artwork?",
                    "Kobee Studio IPC",
                    wx.YES_NO | wx.ICON_QUESTION,
                    dialog,
                ) != wx.YES:
                    dialog.place_button.Enable()
                    return
                dialog.updateFootprint = None
                place_artwork(dialog, buzzard)

        def place_artwork(dialog, _buzzard):
            nonlocal pending_move
            settings = dialog.CurrentSettings()
            is_new = dialog.updateFootprint is None
            if getattr(dialog, "_tool", "") == "Variables":
                feature = {
                    "kind": "variable_label",
                    "template": settings.get("VariableTemplateText", ""),
                    "rendered_value": settings.get("MultiLineText", ""),
                }
                payload = build_footprint_payload(
                    settings,
                    document=dialog.artwork.document,
                    feature=feature,
                )
                # Variables are resolved for the current project and then
                # placed through the ordinary Kobee artwork path. That gives
                # them the same filled/inverted knockout containers as a
                # normal label, instead of limiting them to native text.
                placed = placement.place(
                    dialog.artwork,
                    payload,
                    dialog.output_layer,
                    output_layers=dialog.output_layers,
                    old_footprint=dialog.updateFootprint,
                    start_interactive_move=False,
                )
                pending_move = placed if is_new else None
                dialog.EndModal(wx.ID_OK)
                return

            feature = None
            if dialog.artwork.header is not None:
                feature = {"kind": "connector_overlay", "data": dialog.artwork.header.to_dict()}
            elif dialog.artwork.component_callout is not None:
                feature = {
                    "kind": (
                        "component_array"
                        if dialog.artwork.component_callout.array_count > 1
                        else "component_callout"
                    ),
                    "data": dialog.artwork.component_callout.to_dict(),
                }
            elif any(getattr(item, "kind", "") == "graphic" for item in dialog.artwork.document.objects):
                feature = {"kind": "imported_graphic", "data": dialog.artwork.document.to_dict()}
            payload = build_footprint_payload(
                settings,
                document=dialog.artwork.document,
                feature=feature,
            )
            placed = placement.place(
                dialog.artwork,
                payload,
                dialog.output_layer,
                output_layers=dialog.output_layers,
                old_footprint=dialog.updateFootprint,
                start_interactive_move=False,
            )
            pending_move = placed if is_new else None
            dialog.EndModal(wx.ID_OK)

        geometry = TextGeometry()
        _trace("constructing editor")
        resume_state = None
        while True:
            dialog = MainDialog(
                None,
                str(config_dir / "ipc-config.json"),
                geometry.buzzard,
                place,
                editor_session=session,
                build_label="IPC",
            )
            if resume_state is not None and hasattr(dialog, "restore_session_state"):
                dialog.restore_session_state(resume_state)
            _trace("editor constructed")
            configure_window_branding(dialog, BRAND_ICON, wx)
            app.SetTopWindow(dialog)
            def focus_existing_dialog():
                if not dialog or dialog.IsBeingDeleted():
                    return
                if dialog.IsIconized():
                    dialog.Iconize(False)
                # On macOS, wx.Raise alone cannot bring this separate IPC
                # helper process ahead of another application.
                activate_application()
                app.SetTopWindow(dialog)
                dialog.Show(True)
                dialog.Raise()
                raised = raise_window(dialog.GetHandle())
                dialog.SetFocus()
                if not raised:
                    dialog.RequestUserAttention(wx.USER_ATTENTION_INFO)
                # Cocoa occasionally ignores Raise while the KiCad click is
                # still the active event. A brief top-most pulse makes the
                # newly shown dialog reliably surface without leaving it as a
                # permanently floating palette.
                if sys.platform == "darwin" and not getattr(dialog, "_kobee_front_pulse", False):
                    dialog._kobee_front_pulse = True
                    dialog.ToggleWindowStyle(wx.STAY_ON_TOP)

                    def clear_front_pulse():
                        if dialog and not dialog.IsBeingDeleted() and getattr(dialog, "_kobee_front_pulse", False):
                            dialog.ToggleWindowStyle(wx.STAY_ON_TOP)
                            dialog._kobee_front_pulse = False

                    wx.CallLater(450, clear_front_pulse)

            singleton.attach(lambda: wx.CallAfter(focus_existing_dialog))
            _trace("showing editor")
            try:
                if startup_action == "add-designator":
                    dialog._select_tool("Designators")
                    # Keep the style editor and live reference preview in the
                    # main window.  The user explicitly applies after seeing
                    # the selected footprint rendered there.
                    wx.CallAfter(dialog.prepare_designators, "selected", True)
                elif startup_action in ("remove-designators", "remove-silkscreen"):
                    dialog._select_tool("Cleanup")
                    wx.CallAfter(dialog.run_board_cleanup, "designators" if startup_action == "remove-designators" else "silkscreen", "selected")
                # The IPC helper is a separate macOS application.  Queue the
                # activation after the modal window exists so Kobee opens in
                # front of PCB Editor, not behind it.
                wx.CallAfter(focus_existing_dialog)
                dialog.ShowModal()
                restart_requested = bool(getattr(dialog, "restart_requested", False))
                resume_state = getattr(dialog, "restart_state", None)
            finally:
                dialog.Destroy()
            if not restart_requested:
                break
        if pending_move is not None:
            try:
                placement.start_interactive_move(pending_move)
            except Exception as error:
                traceback.print_exc()
                message_box(
                    "The artwork was created, but KiCad could not attach it to the cursor:\n\n{}".format(error),
                    "Kobee Studio IPC",
                    wx.OK | wx.ICON_WARNING,
                )
    except Exception as error:
        traceback.print_exc()
        print("Kobee Studio IPC startup failed: {}".format(error), file=sys.stderr)
        message_box(str(error), "Kobee Studio IPC", wx.OK | wx.ICON_ERROR)
        return 1
    finally:
        if session is not None:
            session.close()
        if singleton is not None:
            singleton.release()
    return 0


if __name__ == "__main__":
    exit_code = main()
    if sys.platform == "win32":
        # wx can deadlock during interpreter teardown after KiCad's blocking
        # interactive-move command. All plugin work is complete at this point.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(exit_code)
    raise SystemExit(exit_code)
