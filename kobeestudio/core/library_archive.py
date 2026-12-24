"""Safe portable archive support for a user's Kobee Studio data library."""

from __future__ import annotations

import shutil
import os
import tempfile
import uuid
import zipfile
import zlib
from pathlib import Path


_ALLOWED_PREFIXES = ("assets/v1/", "profiles/v1/", "labels/v1/", "fonts/v1/", "component-presets/v1/", "reference-templates/v1/", "variable-templates/v1/", "project-data/v1/", "recovery/v1/")
_MAX_FILES = 10000
_MAX_UNCOMPRESSED_BYTES = 256 * 1024 * 1024
_MAX_SINGLE_FILE_BYTES = 64 * 1024 * 1024


def _allowed(relative: str) -> bool:
    return relative == "preferences.json" or relative.startswith(_ALLOWED_PREFIXES)


def _open_archive(source: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(str(source), "r")
    except zipfile.BadZipFile as error:
        raise ValueError("This file is empty, damaged or not a Kobee Studio backup.") from error


def _validated_members(archive: zipfile.ZipFile):
    """Validate archive bounds before extracting a single byte."""
    infos = archive.infolist()
    files = [info for info in infos if not info.is_dir()]
    if len(files) > _MAX_FILES or sum(info.file_size for info in files) > _MAX_UNCOMPRESSED_BYTES:
        raise ValueError("Library archive is too large")
    safe = []
    for info in files:
        if info.file_size > _MAX_SINGLE_FILE_BYTES:
            raise ValueError("Library archive contains an oversized file")
        if info.flag_bits & 0x1:
            raise ValueError("This backup is password protected. Kobee Studio cannot restore it.")
        relative = Path(info.filename)
        if relative.is_absolute() or ".." in relative.parts or not _allowed(relative.as_posix()):
            raise ValueError("This file is not a Kobee Studio backup.")
        safe.append((info, relative))
    if not safe:
        raise ValueError("This file contains no Kobee Studio data.")
    return safe


def _extract(archive: zipfile.ZipFile, info: zipfile.ZipInfo, target: Path) -> None:
    """Copy one member, reporting damaged data as an ordinary restore error."""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with archive.open(info, "r") as incoming, target.open("xb") as output:
            shutil.copyfileobj(incoming, output)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as error:
        raise ValueError("This backup is damaged and cannot be restored.") from error


def _target_without_symlink_parent(root: Path, relative: Path) -> Path:
    """Avoid writing through a pre-existing symlink during merge import."""
    current = root
    for part in relative.parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise ValueError("Library destination contains a symlinked folder")
    return root / relative


def export_library(source_root: Path, destination: Path) -> int:
    """Write portable user data, including reusable Project Data fields, to a zip."""
    source_root, destination = Path(source_root), Path(destination)
    files = []
    for path in sorted(source_root.rglob("*")) if source_root.exists() else ():
        if path.is_symlink() or not path.is_file() or path.resolve() == destination.resolve():
            continue
        relative = path.relative_to(source_root).as_posix()
        if _allowed(relative):
            files.append((path, relative))
    if len(files) > _MAX_FILES or sum(path.stat().st_size for path, _relative in files) > _MAX_UNCOMPRESSED_BYTES:
        raise ValueError("Kobee Studio data is too large to back up safely")
    if not files:
        raise ValueError("There is no Kobee Studio data to back up yet.")
    for path, relative in files:
        # Restore enforces the same limit, so never write a backup it refuses.
        if path.stat().st_size > _MAX_SINGLE_FILE_BYTES:
            raise ValueError("{} is too large to back up".format(relative))
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".library-export-", suffix=".zip", dir=str(destination.parent))
    os.close(descriptor)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path, relative in files:
                archive.write(str(path), relative)
        os.replace(temporary, str(destination))
    except Exception:
        try: os.unlink(temporary)
        except OSError: pass
        raise
    return len(files)


def import_library(source: Path, destination_root: Path) -> int:
    """Merge an exported library without overwriting existing local files."""
    source, destination_root = Path(source), Path(destination_root)
    with _open_archive(source) as archive:
        safe = _validated_members(archive)
        copied = 0
        for info, relative in safe:
            target = _target_without_symlink_parent(destination_root, relative)
            if target.exists():
                continue
            _extract(archive, info, target)
            copied += 1
    return copied


def restore_library(source: Path, destination_root: Path) -> int:
    """Replace the portable library contents from a validated archive.

    The caller must obtain an explicit confirmation: existing preferences,
    assets, profiles, reusable Project Data fields, and quick labels are moved aside before replacement, so
    an interrupted write can restore the prior library rather than half-merge
    unrelated records.
    """
    source, destination_root = Path(source), Path(destination_root)
    destination_root.mkdir(parents=True, exist_ok=True)
    with _open_archive(source) as archive:
        safe = _validated_members(archive)
        staging = Path(tempfile.mkdtemp(prefix=".library-restore-", dir=str(destination_root.parent)))
        backup = destination_root.parent / ".library-backup-{}".format(uuid.uuid4())
        roots = ("assets", "profiles", "labels", "fonts", "component-presets", "reference-templates", "variable-templates", "project-data", "recovery", "preferences.json")
        installed = []
        try:
            for info, relative in safe:
                _extract(archive, info, staging / relative)
            backup.mkdir()
            for name in roots:
                current = destination_root / name
                if current.exists() or current.is_symlink():
                    os.replace(str(current), str(backup / name))
            for name in roots:
                incoming = staging / name
                if incoming.exists():
                    os.replace(str(incoming), str(destination_root / name))
                    installed.append(name)
        except Exception:
            for name in roots:
                current, prior = destination_root / name, backup / name
                has_prior = prior.exists() or prior.is_symlink()
                if not has_prior and name not in installed:
                    continue
                if current.exists() or current.is_symlink():
                    if current.is_dir() and not current.is_symlink():
                        shutil.rmtree(str(current))
                    else:
                        current.unlink()
                if has_prior:
                    os.replace(str(prior), str(current))
            # Empty once every item is back; rmdir never discards saved data.
            try: backup.rmdir()
            except OSError: pass
            raise
        finally:
            shutil.rmtree(str(staging), ignore_errors=True)
        shutil.rmtree(str(backup), ignore_errors=True)
    return len(safe)


def reset_library(destination_root: Path) -> None:
    """Remove all mutable library data, leaving the bundled defaults intact."""
    destination_root = Path(destination_root)
    destination_root.mkdir(parents=True, exist_ok=True)
    names = ("assets", "profiles", "labels", "fonts", "component-presets", "reference-templates", "variable-templates", "project-data", "recovery", "preferences.json")
    tombstone = destination_root.parent / ".library-reset-{}".format(uuid.uuid4())
    try:
        tombstone.mkdir()
        for name in names:
            current = destination_root / name
            if current.exists() or current.is_symlink():
                os.replace(str(current), str(tombstone / name))
    except Exception:
        for name in names:
            prior, current = tombstone / name, destination_root / name
            if prior.exists() or prior.is_symlink():
                os.replace(str(prior), str(current))
        raise
    shutil.rmtree(str(tombstone), ignore_errors=True)
