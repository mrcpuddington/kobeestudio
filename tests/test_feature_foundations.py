"""Checks for measurement preferences and persistent profiles."""

from __future__ import annotations

import json
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kobeestudio.core.app_preferences import AppPreferences, AppPreferencesStore
from kobeestudio.core.data_paths import project_data_root, user_config_root, user_data_root
from kobeestudio.core.data_health import backup_data_issues, scan_user_data
from kobeestudio.core.library_archive import export_library, import_library, reset_library, restore_library
from kobeestudio.core.measurement_units import (
    MeasurementUnit,
    format_measurement,
    from_millimetres,
    to_millimetres,
)
from kobeestudio.core.settings_profiles import SettingsProfileStore, profile_module_for_mode


class DataPathTests(unittest.TestCase):
    def test_platform_data_roots_are_outside_the_install(self):
        self.assertEqual(
            Path("/Users/test/Library/Application Support/Kobee Studio"),
            user_data_root("darwin", {}, Path("/Users/test")),
        )
        self.assertEqual(
            Path("/projects/board/.kobeestudio"),
            project_data_root("/projects/board/design.kicad_pro"),
        )
        self.assertEqual(
            Path("/projects/board/.kobeestudio"),
            project_data_root("/projects/board/design.kicad_pcb"),
        )
        self.assertEqual(
            Path("/home/test/.config/kobee-studio"),
            user_config_root("linux", {}, Path("/home/test"), wx_config_dir="/home/test"),
        )
        self.assertEqual(
            Path("/xdg/cfg/kobee-studio"),
            user_config_root("linux", {"XDG_CONFIG_HOME": "/xdg/cfg"}, Path("/home/test")),
        )
        self.assertEqual(
            Path("/Users/test/Library/Preferences/kobee-studio"),
            user_config_root("darwin", {}, Path("/Users/test"), wx_config_dir="/Users/test/Library/Preferences"),
        )


class AppPreferencesTests(unittest.TestCase):
    def test_preferences_persist_and_corrupt_files_fall_back_safely(self):
        with tempfile.TemporaryDirectory() as directory:
            store = AppPreferencesStore(Path(directory))
            store.save(AppPreferences(appearance="dark", measurement_unit="mil"))
            reopened = AppPreferencesStore(Path(directory)).load()
            self.assertEqual("dark", reopened.appearance)
            self.assertIs(MeasurementUnit.MILS, reopened.measurement_unit)
            store.path.write_text("not json", encoding="utf-8")
            self.assertEqual(AppPreferences(), store.load())
            with self.assertRaises(ValueError):
                store.save(AppPreferences(appearance="light"))

    def test_hidden_bundled_library_entries_persist_without_changing_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            store = AppPreferencesStore(Path(directory))
            store.save(AppPreferences(hidden_symbol_ids=("builtin.ground",), hidden_label_ids=("gnd",)))
            reopened = store.load()
            self.assertEqual(("builtin.ground",), reopened.hidden_symbol_ids)
            self.assertEqual(("gnd",), reopened.hidden_label_ids)

    def test_favourite_fonts_default_to_kibuzzard_faces_and_can_be_removed(self):
        defaults = AppPreferences()
        self.assertEqual(
            ("FreddySpark-Regular", "UbuntuMono-B", "mplus-1mn-medium"),
            defaults.favourite_font_names,
        )
        with tempfile.TemporaryDirectory() as directory:
            store = AppPreferencesStore(Path(directory))
            store.save(AppPreferences(favourite_font_names=("System Sans",)))
            self.assertEqual(
                ("System Sans",),
                AppPreferencesStore(Path(directory)).load().favourite_font_names,
            )

    def test_system_fonts_are_explicitly_enabled_and_persisted(self):
        self.assertEqual((), AppPreferences().enabled_system_font_names)
        with tempfile.TemporaryDirectory() as directory:
            store = AppPreferencesStore(Path(directory))
            store.save(AppPreferences(enabled_system_font_names=("SF Pro", "Avenir Next")))
            self.assertEqual(
                ("Avenir Next", "SF Pro"),
                AppPreferencesStore(Path(directory)).load().enabled_system_font_names,
            )


class MeasurementUnitTests(unittest.TestCase):
    def test_mils_round_trip_without_changing_internal_millimetres(self):
        self.assertAlmostEqual(100.0, from_millimetres(2.54, MeasurementUnit.MILS))
        self.assertAlmostEqual(2.54, to_millimetres(100.0, "mils"))
        self.assertEqual("100.0 mil", format_measurement(2.54, "mil", decimals=1))

    def test_non_finite_and_unknown_values_are_rejected(self):
        with self.assertRaises(ValueError):
            to_millimetres(float("nan"), "mm")
        with self.assertRaises(ValueError):
            MeasurementUnit.parse("inch")


class SettingsProfileStoreTests(unittest.TestCase):
    def test_modes_map_to_independent_profile_modules(self):
        self.assertEqual("labels", profile_module_for_mode("Label"))
        self.assertEqual("component_arrays", profile_module_for_mode("Component Array"))
        with self.assertRaises(ValueError):
            profile_module_for_mode("unknown")
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "do not match"):
                SettingsProfileStore(Path(directory)).save(
                    "labels",
                    "Wrong module",
                    {"StudioModeChoice": "Component Array"},
                )

    def test_module_profiles_persist_recall_update_and_default(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsProfileStore(Path(directory))
            profile = store.save(
                "labels",
                "Fine silk",
                {"height_mm": 1.2, "measurement_unit": "mil"},
                make_default=True,
            )
            reopened = SettingsProfileStore(Path(directory))
            self.assertEqual(profile.profile_id, reopened.default_id("labels"))
            self.assertEqual(1.2, reopened.load("labels").settings["height_mm"])

            updated = reopened.save(
                "labels",
                "Fine silk",
                {"height_mm": 1.5},
                profile_id=profile.profile_id,
            )
            self.assertEqual(profile.created_at, updated.created_at)
            self.assertEqual(1.5, reopened.load("labels", profile.profile_id).settings["height_mm"])
            self.assertEqual((), reopened.list("pin_headers"))

            reopened.delete("labels", profile.profile_id)
            self.assertIsNone(reopened.default_id("labels"))
            with self.assertRaises(LookupError):
                reopened.load("labels", profile.profile_id)

    def test_profile_files_are_versioned_json_and_names_are_unique_per_module(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsProfileStore(Path(directory))
            profile = store.save("labels", "Default", {"padding": 0.3})
            path = Path(directory) / "profiles" / "v1" / "labels" / "items" / (profile.profile_id + ".json")
            self.assertEqual(1, json.loads(path.read_text(encoding="utf-8"))["schema_version"])
            with self.assertRaisesRegex(ValueError, "already exists"):
                store.save("labels", "default", {})
            store.save("pin_headers", "Default", {})

    def test_corrupt_or_misfiled_profiles_do_not_break_other_profiles(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsProfileStore(Path(directory))
            valid = store.save("labels", "Valid", {"HeightCtrl": 1.2})
            item_root = Path(directory) / "profiles" / "v1" / "labels" / "items"
            (item_root / "broken.json").write_text("not json", encoding="utf-8")
            payload = json.loads((item_root / (valid.profile_id + ".json")).read_text(encoding="utf-8"))
            payload["module"] = "pin_headers"
            (item_root / "00000000-0000-0000-0000-000000000000.json").write_text(
                json.dumps(payload), encoding="utf-8"
            )
            self.assertEqual((valid,), store.list("labels"))


class PortableLibraryTests(unittest.TestCase):
    def test_export_then_import_merges_only_allowed_library_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target, archive = root / "source", root / "target", root / "library.zip"
            (source / "labels" / "v1" / "items").mkdir(parents=True)
            (source / "labels" / "v1" / "items" / "label.json").write_text("{}", encoding="utf-8")
            (source / "unrelated.txt").write_text("not portable", encoding="utf-8")
            self.assertEqual(1, export_library(source, archive))
            self.assertEqual(1, import_library(archive, target))
            self.assertTrue((target / "labels" / "v1" / "items" / "label.json").is_file())
            self.assertFalse((target / "unrelated.txt").exists())

    def test_project_data_catalog_and_recovery_copies_are_portable(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target, archive = root / "source", root / "target", root / "library.zip"
            catalog = source / "project-data" / "v1" / "catalog.json"
            catalog.parent.mkdir(parents=True)
            catalog.write_text('{"schema_version": 1}', encoding="utf-8")
            recovery = source / "recovery" / "v1" / "20260815T000000Z" / "preferences.json"
            recovery.parent.mkdir(parents=True)
            recovery.write_text("not json", encoding="utf-8")
            self.assertEqual(2, export_library(source, archive))
            self.assertEqual(2, import_library(archive, target))
            self.assertTrue((target / "project-data" / "v1" / "catalog.json").is_file())
            self.assertTrue((target / "recovery" / "v1" / "20260815T000000Z" / "preferences.json").is_file())

    def test_restore_replaces_existing_portable_library_content(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, target, archive = root / "source", root / "target", root / "library.zip"
            (source / "preferences.json").parent.mkdir(parents=True)
            (source / "preferences.json").write_text('{"appearance": "dark"}', encoding="utf-8")
            (target / "preferences.json").parent.mkdir(parents=True)
            (target / "preferences.json").write_text('{"appearance": "light"}', encoding="utf-8")
            self.assertEqual(1, export_library(source, archive))
            self.assertEqual(1, restore_library(archive, target))
            self.assertIn("dark", (target / "preferences.json").read_text(encoding="utf-8"))

    def test_reset_removes_only_mutable_library_content(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "assets" / "v1").mkdir(parents=True)
            (root / "labels" / "v1").mkdir(parents=True)
            (root / "preferences.json").write_text("{}", encoding="utf-8")
            (root / "unrelated.txt").write_text("keep", encoding="utf-8")
            reset_library(root)
            self.assertFalse((root / "assets").exists())
            self.assertFalse((root / "labels").exists())
            self.assertFalse((root / "preferences.json").exists())
            self.assertTrue((root / "unrelated.txt").is_file())


class DataHealthTests(unittest.TestCase):
    def test_scan_accepts_large_catalog_written_by_font_refresh(self):
        from kobeestudio.core.font_library import FontLibraryStore

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = FontLibraryStore(root)
            families = [{"family": "Acceptance font", "description": "x" * (1100 * 1024)}]
            response = io.BytesIO(json.dumps({"familyMetadataList": families}).encode())
            with patch("kobeestudio.core.font_library._urlopen", return_value=response):
                self.assertEqual(tuple(families), store.refresh_catalog())
            original = store.catalog_path.read_bytes()
            self.assertGreater(len(original), 1024 * 1024)
            self.assertEqual((), scan_user_data(root))
            self.assertEqual(original, store.catalog_path.read_bytes())

            # A catalogue exception must not relax ordinary record limits.
            (root / "preferences.json").write_text(json.dumps({"padding": "x" * (1100 * 1024)}))
            issues = scan_user_data(root)
            self.assertEqual(["preferences.json"], [issue.relative_path for issue in issues])
            self.assertIn("1 MiB", issues[0].detail)

    def test_scan_still_bounds_font_catalog_size(self):
        from kobeestudio.core.font_library import MAX_CATALOG_BYTES

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = root / "fonts" / "v1" / "catalog.json"
            catalog.parent.mkdir(parents=True)
            with catalog.open("wb") as stream:
                stream.seek(MAX_CATALOG_BYTES)
                stream.write(b"x")
            issues = scan_user_data(root)
            self.assertEqual(["fonts/v1/catalog.json"], [issue.relative_path for issue in issues])
            self.assertIn("16 MiB", issues[0].detail)

    def test_scan_reports_invalid_data_and_backup_keeps_original_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            broken = root / "preferences.json"
            broken.write_text("not json", encoding="utf-8")
            issues = scan_user_data(root)
            self.assertEqual(("preferences.json",), tuple(issue.relative_path for issue in issues))
            backup = backup_data_issues(root, issues)
            self.assertEqual("not json", broken.read_text(encoding="utf-8"))
            self.assertEqual("not json", (backup / "preferences.json").read_text(encoding="utf-8"))
            self.assertTrue((backup / "report.json").is_file())

    def test_scan_reports_unsupported_schema_instead_of_silently_ignoring_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = root / "project-data" / "v1" / "catalog.json"
            catalog.parent.mkdir(parents=True)
            catalog.write_text('{"schema_version": 999}', encoding="utf-8")
            issues = scan_user_data(root)
            self.assertEqual(1, len(issues))
            self.assertIn("Unsupported schema", issues[0].detail)


if __name__ == "__main__":
    unittest.main()
