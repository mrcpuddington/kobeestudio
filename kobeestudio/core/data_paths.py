"""Stable user/project data locations kept outside the installed package."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Mapping, Optional, Union


APP_DIRECTORY_NAME = "kobee-studio"
PROJECT_DATA_DIRECTORY = ".kobeestudio"

_SAVED_ITEMS = (
    "preferences.json", "profiles", "assets", "labels", "fonts", "component-presets",
    "reference-templates", "variable-templates", "project-data",
)
_COPIED_NOTE = "copied-to-new-folder.txt"


def user_data_root(
    platform: Optional[str] = None,
    environment: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    """Return a per-user update-safe data root without depending on wx."""
    platform = platform or sys.platform
    environment = environment if environment is not None else os.environ
    home = Path(home) if home is not None else Path.home()
    if platform == "win32":
        base = Path(environment.get("APPDATA") or environment.get("LOCALAPPDATA") or home / "AppData" / "Roaming")
        return base / "Kobee Studio"
    if platform == "darwin":
        return home / "Library" / "Application Support" / "Kobee Studio"
    return Path(environment.get("XDG_DATA_HOME") or home / ".local" / "share") / APP_DIRECTORY_NAME


def user_config_root(
    platform: Optional[str] = None,
    environment: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
    wx_config_dir: Optional[Union[str, Path]] = None,
) -> Path:
    """Return a per-user config directory, following XDG on Linux."""
    platform = platform or sys.platform
    environment = environment if environment is not None else os.environ
    home = Path(home) if home is not None else Path.home()
    if platform not in ("win32", "darwin"):
        # wxGTK's StandardPaths.GetUserConfigDir() returns $HOME rather than ~/.config.
        return Path(environment.get("XDG_CONFIG_HOME") or home / ".config") / APP_DIRECTORY_NAME
    if wx_config_dir is not None:
        return Path(wx_config_dir) / APP_DIRECTORY_NAME
    if platform == "win32":
        base = Path(environment.get("APPDATA") or environment.get("LOCALAPPDATA") or home / "AppData" / "Roaming")
        return base / APP_DIRECTORY_NAME
    return home / "Library" / "Preferences" / APP_DIRECTORY_NAME


def copy_older_linux_data(
    config_root: Path,
    platform: Optional[str] = None,
    home: Optional[Path] = None,
) -> bool:
    """Bring saved items over from the folder used on Linux up to 1.5.20.

    Those versions kept them in ~/kobee-studio. The old folder stays as it is,
    apart from a note that stops a later reset from bringing the items back.
    """
    if not (platform or sys.platform).startswith("linux"):
        return False
    config_root = Path(config_root)
    old = (Path(home) if home is not None else Path.home()) / APP_DIRECTORY_NAME
    items = [name for name in _SAVED_ITEMS if (old / name).exists()]
    if not items or (old / _COPIED_NOTE).exists() or old.resolve() == config_root.resolve():
        return False
    if any((config_root / name).exists() for name in _SAVED_ITEMS):
        return False
    # Copy everything before moving any of it into place, so that a full disk
    # leaves nothing behind and the next start can try again.
    with tempfile.TemporaryDirectory(prefix=".copy-", dir=str(config_root)) as directory:
        for name in items:
            source, target = old / name, Path(directory) / name
            shutil.copytree(source, target) if source.is_dir() else shutil.copy2(source, target)
        for name in items:
            (Path(directory) / name).rename(config_root / name)
    (old / _COPIED_NOTE).write_text(
        "Kobee Studio now keeps these files in {}\nThis older copy is no longer used.\n".format(config_root),
        encoding="utf-8",
    )
    return True


def project_data_root(project: Union[str, Path]) -> Path:
    """Return the data directory beside a project directory or KiCad project file."""
    path = Path(project).expanduser()
    if path.suffix.lower() in (".kicad_pcb", ".kicad_pro", ".brd", ".pro"):
        path = path.parent
    return path / PROJECT_DATA_DIRECTORY
