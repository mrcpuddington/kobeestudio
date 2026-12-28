"""wx controls for Kobee Project Data, kept separate from artwork pages."""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from dataclasses import replace

import wx

from ..core.project_data import (
    DEFAULT_FIELDS,
    FIELD_TYPES,
    FieldDefinition,
    ProjectData,
    ProjectDataCatalog,
    ProjectDataConflictError,
    ProjectDataRecoveryError,
    adopt_kicad_variables,
    fields_for,
    generated_variables,
    merge_kicad_variables,
)
from .themed_controls import (
    FieldFlow, FieldFocusScroll, SurfacePanel, ThemedActionButton, ThemedCheckBox, ThemedChoice, ThemedListBox, ThemedTextField,
    add_dialog_footer, set_wrapped_label, styled_text,
)
from .theme import apply_native_theme, design_colours, ui_font


def _theme_rebuilt_controls(page):
    """Reapply colours after replacing native fields, including on Cocoa."""
    colours = design_colours(wx)
    palette = {"surface": colours["panel"], "active": colours["field"], "text": colours["text"]}
    page.SetBackgroundColour(palette["surface"])
    page.SetForegroundColour(palette["text"])
    apply_native_theme(page, wx, palette)
    page.Refresh(False)


def _readable_time(value):
    """Show a stored UTC timestamp as a short date and time."""
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    return "{} {}".format(moment.day, moment.strftime("%b %Y, %H:%M"))


def _field_value(control, field):
    if field.field_type == "checkbox":
        return control.GetValue()
    return control.GetStringSelection() if field.field_type == "choice" else control.GetValue()


def _control(parent, field, value):
    if field.field_type == "checkbox":
        return ThemedCheckBox(parent, label="Enabled", value=bool(value))
    if field.field_type == "choice":
        control = ThemedChoice(parent, choices=field.choices)
        control.SetStringSelection(str(value))
        return control
    return ThemedTextField(parent, value=value, multiline=field.field_type == "multiline")


class FieldDefinitionDialog(wx.Dialog):
    """Small shared editor for local, reusable, and global field definitions."""

    def __init__(self, parent, scope, *, reusable=False, title="Add custom field"):
        super().__init__(parent, title=title, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.scope = scope
        self.reusable = reusable
        root = wx.BoxSizer(wx.VERTICAL)
        grid = FieldFlow()
        root.Add(grid, 0, wx.EXPAND | wx.ALL, 20)
        self.label = ThemedTextField(self)
        grid.add_field(styled_text(self, "Label", "muted", 0.93), self.label)
        self.key = ThemedTextField(self)
        grid.add_field(styled_text(self, "KiCad key", "muted", 0.93), self.key)
        self.field_type = ThemedChoice(self, choices=FIELD_TYPES); self.field_type.SetStringSelection("text")
        grid.add_field(styled_text(self, "Type", "muted", 0.93), self.field_type)
        self.choices = ThemedTextField(self); self.choices.SetDescriptiveText("Comma-separated")
        grid.add_field(styled_text(self, "Choices", "muted", 0.93), self.choices)
        self.default_value = ThemedTextField(self)
        grid.add_field(styled_text(self, "Default value", "muted", 0.93), self.default_value)
        self.help_text = ThemedTextField(self)
        grid.add_field(styled_text(self, "Help text", "muted", 0.93), self.help_text, wide=True)
        note = styled_text(self, "Reusable fields automatically appear in every project. Values remain local to each project.", "muted", 0.93)
        note.Wrap(420); root.Add(note, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 20)
        root.SetMinSize(wx.Size(460, -1))
        add_dialog_footer(self, root, "Add field")
        self.SetSizerAndFit(root); self.SetMinSize(wx.Size(440, -1))
        _theme_rebuilt_controls(self)
        self._key_touched = False
        self.label.Bind(wx.EVT_TEXT, self._suggest_key)
        self.key.Bind(wx.EVT_TEXT, self._on_key_changed)

    def _on_key_changed(self, event):
        self._key_touched = True
        event.Skip()

    def _suggest_key(self, event):
        if not self._key_touched:
            self.key.ChangeValue(re.sub(r"[^A-Z0-9]+", "_", self.label.GetValue().upper()).strip("_")[:64])
        event.Skip()

    def definition(self):
        field_type = self.field_type.GetStringSelection()
        choices = tuple(part.strip() for part in self.choices.GetValue().split(",") if part.strip())
        default_value = self.default_value.GetValue()
        if field_type == "checkbox":
            default_value = default_value.strip().casefold() in ("1", "true", "yes", "on")
        return FieldDefinition(
            "custom_" + uuid.uuid4().hex, self.label.GetValue(), self.key.GetValue(), self.scope,
            field_type, self.help_text.GetValue(), choices, default_value, False,
        )


class ProjectDataPage(FieldFocusScroll, wx.ScrolledWindow):
    """A non-artwork main page backed by the Project Data core model."""

    family = "project_data"

    def __init__(self, parent, editor):
        super().__init__(parent, style=wx.VSCROLL | wx.TAB_TRAVERSAL | wx.BORDER_NONE)
        self.editor = editor
        self.SetScrollRate(0, 12)
        self.root = wx.BoxSizer(wx.VERTICAL); self.SetSizer(self.root)
        self.project_data = ProjectData.empty(); self.catalog = ProjectDataCatalog.empty()
        self.controls = {}; self.history = None; self._adoption_checked = False; self._dirty = False
        self.usable = False; self.status = ""; self._columns = None; self._notes = []
        self.Bind(wx.EVT_SIZE, self._on_size)
        self.reload(editor.project_data, editor.project_data_catalog)

    def set_measurement_unit(self, unit):
        return None

    def _on_size(self, event):
        self._schedule_layout()
        event.Skip()

    def _schedule_layout(self, **kwargs):
        """Fit the columns, wrapped notes and scroll range to the page width."""
        width = self.GetClientSize().width
        if width <= 0:
            return
        side_by_side = width >= 860
        if self._columns is not None:
            self._columns.SetOrientation(wx.HORIZONTAL if side_by_side else wx.VERTICAL)
        for note, text, full_width in self._notes:
            available = width if full_width or not side_by_side else width // 2
            set_wrapped_label(note, text, max(200, available - 48))
        # Fields only know their height once their column has a width.
        self.SetVirtualSize(wx.Size(width, max(1, self.GetVirtualSize().height)))
        self.Layout()
        self.FitInside()
        self.Layout()

    def _note(self, text, colour="muted", full_width=False):
        note = styled_text(self, text, colour, 0.93)
        self._notes.append((note, text, full_width))
        return note

    def _set_status(self, text):
        """Show progress beside the save and sync buttons in the footer."""
        self.status = text
        update = getattr(self.editor, "update_project_actions", None)
        if update is not None:
            update(text)

    def reload(self, project_data, catalog):
        self.project_data, self.catalog = project_data, catalog
        self._columns = None; self._notes = []; self.usable = False
        self.root.Clear(True); self.controls = {}
        self._dirty = False
        if self.editor.project_path is None:
            self._message("Save the active board as a KiCad project before using Project Data.")
            return
        if self.editor.project_data_recovery_error:
            self._message(
                "Kobee could not safely read {}. No data will be overwritten until you explicitly back it up and start a new record.\n\n{}".format(
                    self.editor.project_data_store.path, self.editor.project_data_recovery_error,
                ),
                ThemedActionButton(self, "Back up unreadable record and start new…", self._recover_bad_record, primary=True),
            )
            return
        self.usable = True
        self._record_bar()
        self._columns = wx.BoxSizer(wx.HORIZONTAL)
        left, right = wx.BoxSizer(wx.VERTICAL), wx.BoxSizer(wx.VERTICAL)
        self._columns.Add(left, 1, wx.EXPAND)
        line = wx.Panel(self, size=wx.Size(1, 1)); line.SetMinSize(wx.Size(1, 1))
        line.SetBackgroundColour(design_colours(wx)["line"])
        self._columns.Add(line, 0, wx.EXPAND)
        self._columns.Add(right, 1, wx.EXPAND)
        self.root.Add(self._columns, 1, wx.EXPAND)
        self._field_section(left, "Project details", "project", self.project_data.project_values, 2)
        self._field_section(left, "Revision draft", "revision", self.project_data.revision_draft, 3)
        self._history_section(right)
        self._variables_section(right)
        self._finish_rebuild("Changes are saved only when you choose Save or Sync.")

    def _message(self, text, button=None):
        self._heading(self.root, "Project Data")
        self.root.Add(self._note(text, "text", full_width=True), 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 20)
        if button is not None:
            self.root.Add(button, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 20)
        self._finish_rebuild("")

    def _finish_rebuild(self, status):
        _theme_rebuilt_controls(self)
        self._schedule_layout()
        self._set_status(status)

    def _record_bar(self):
        """Say which record is open and when KiCad last received it."""
        path = self.editor.project_data_store.path
        record = "{}/{}".format(path.parent.name, path.name)
        if self.project_data.sync_pending:
            record += " · KiCad sync pending, choose Sync to KiCad to try again"
        elif self.project_data.last_synced_at:
            record += " · Last synced {}".format(_readable_time(self.project_data.last_synced_at))
        else:
            record += " · Not yet synced to KiCad"
        bar = SurfacePanel(self, grid="grid", bottom=True)
        bar.SetMinSize(wx.Size(-1, 48))
        row = wx.BoxSizer(wx.HORIZONTAL); bar.SetSizer(row)
        self.record_status = wx.StaticText(bar, label=record, style=wx.ST_ELLIPSIZE_MIDDLE | wx.ST_NO_AUTORESIZE)
        self.record_status.SetFont(ui_font(wx, 0.93))
        self.record_status.SetForegroundColour(design_colours(wx)["muted"])
        self.record_status.keep_colour = True
        self.record_status.SetToolTip(str(path))
        row.Add(self.record_status, 1, wx.ALIGN_CENTER_VERTICAL | wx.LEFT, 20)
        if not self.editor.project_data_record_exists:
            row.Add(ThemedActionButton(bar, "Import a record…", self._import_record, plain=True), 0, wx.ALIGN_CENTER_VERTICAL)
        row.Add(ThemedActionButton(bar, "How Project Data works", self._show_help, plain=True), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.root.Add(bar, 0, wx.EXPAND)

    def _heading(self, sizer, title):
        sizer.Add(styled_text(self, title, scale=1.35, weight="medium"), 0, wx.LEFT | wx.RIGHT | wx.TOP, 20)
        sizer.AddSpacer(10)

    def _actions(self, sizer, *buttons):
        row = wx.WrapSizer(wx.HORIZONTAL, flags=0)
        for label, handler in buttons:
            row.Add(ThemedActionButton(self, label, handler), 0, wx.RIGHT | wx.BOTTOM, 8)
        sizer.Add(row, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 20)

    def maybe_offer_adoption(self):
        if not self or not self.editor.accepts_background_results():
            return
        if self._adoption_checked or self.editor.project_data_record_exists or self.editor.project_path is None:
            return
        self._adoption_checked = True
        variables = self.editor._file_text_variables()
        if not any(str(name).startswith("KOBEE_") for name in variables):
            return
        if wx.MessageBox(
            "This project has existing KOBEE_* KiCad variables but no kobee-project.json. Import recognised values into Project Data?",
            "Adopt existing Kobee variables", wx.YES_NO | wx.ICON_QUESTION, self,
        ) != wx.YES:
            return
        try:
            project_data, catalog = adopt_kicad_variables(variables, self.catalog)
            self.editor.project_data_catalog_store.save(catalog)
            self.editor.project_data_catalog = catalog
            self.editor.save_project_data(project_data)
            self.editor.project_data_record_exists = True
            self.reload(project_data, catalog)
        except ProjectDataConflictError:
            self.editor.resolve_project_data_conflict(self)
        except (OSError, TypeError, ValueError, ProjectDataRecoveryError) as error:
            wx.MessageBox(str(error), "Could not adopt variables", wx.OK | wx.ICON_ERROR, self)

    def _field_section(self, sizer, title, scope, values, columns):
        self._heading(sizer, title)
        fields = FieldFlow(columns)
        # Long text goes last, so it does not split the short fields into rows.
        shown = sorted(fields_for(scope, self.project_data, self.catalog), key=lambda field: field.field_type == "multiline")
        for field in shown:
            value = values.get(field.field_id, field.default_value)
            if scope == "revision" and field.field_id == "default_issue_date" and not value:
                value = date.today().isoformat()
            label = styled_text(self, field.label, "muted", 0.93)
            control = _control(self, field, value)
            control.SetName(field.label)
            if field.help_text: control.SetToolTip(field.help_text)
            for event_type in (wx.EVT_TEXT, wx.EVT_CHOICE, wx.EVT_CHECKBOX):
                control.Bind(event_type, self._mark_dirty)
            fields.add_field(label, control, field.field_type == "multiline")
            self.controls[(scope, field.field_id)] = (field, control)
        sizer.Add(fields, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 20)
        sizer.AddSpacer(12)
        self._actions(
            sizer,
            ("Add custom field…", lambda: self._add_custom(scope)),
            ("Save as reusable…", lambda: self._save_reusable(scope)),
            ("Remove reusable…", lambda: self._remove_reusable(scope)),
        )

    def _history_section(self, sizer):
        self._heading(sizer, "Revision history")
        entries, dates = [], []
        for checkpoint in self.project_data.revisions:
            parts = [
                str(checkpoint.values.get("default_revision", "") or "Untitled revision"),
                str(checkpoint.values.get("default_status", "")),
                "active" if checkpoint.revision_id == self.project_data.active_revision_id else "",
            ]
            entries.append(" · ".join(part for part in parts if part))
            dates.append(_readable_time(checkpoint.created_at))
        self.history = ThemedListBox(self, choices=entries, details=dates)
        self.history.SetMinSize(wx.Size(-1, 98))
        sizer.Add(self.history, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 20)
        sizer.AddSpacer(10)
        self._actions(
            sizer,
            ("View details", self._view_selected),
            ("Restore to draft", self._restore_selected),
            ("Delete…", self._delete_selected),
        )

    def _variables_section(self, sizer):
        self._heading(sizer, "KiCad variables")
        variables = sorted(generated_variables(self.project_data, self.catalog).items())
        self.variable_list = ThemedListBox(
            self, choices=tuple("${%s}" % name for name, _value in variables),
            details=tuple(" ".join(str(value).split()) for _name, value in variables), mono=True,
        )
        self.variable_list.SetMinSize(wx.Size(-1, 194))
        sizer.Add(self.variable_list, 3, wx.EXPAND | wx.LEFT | wx.RIGHT, 20)
        sizer.AddSpacer(10)
        sizer.Add(
            self._note("Sync updates only these names. Your other KiCad variables and title block stay as they are."),
            0, wx.LEFT | wx.RIGHT, 20,
        )
        sizer.AddSpacer(10)
        self._actions(
            sizer,
            ("Copy selected token", self._copy_token),
            ("Preview KiCad changes", self._preview_sync),
        )
        sizer.AddSpacer(8)

    def collect(self, checkpoint=False):
        project_values = dict(self.project_data.project_values); revision_draft = dict(self.project_data.revision_draft)
        for (scope, field_id), (field, control) in self.controls.items():
            target = project_values if scope == "project" else revision_draft
            target[field_id] = field.validate_value(_field_value(control, field))
        result = ProjectData(
            project_values=project_values, local_project_fields=self.project_data.local_project_fields,
            local_revision_fields=self.project_data.local_revision_fields,
            excluded_reusable_field_ids=self.project_data.excluded_reusable_field_ids,
            revision_draft=revision_draft, revisions=self.project_data.revisions,
            active_revision_id=self.project_data.active_revision_id,
            managed_variable_names=self.project_data.managed_variable_names,
            sync_pending=self.project_data.sync_pending,
            last_synced_at=self.project_data.last_synced_at,
        )
        return result.with_checkpoint(revision_draft) if checkpoint else result

    def _save(self, event=None):
        try:
            self.editor.save_project_data(self.collect())
            self.reload(self.editor.project_data, self.catalog)
            self._set_status("Project details saved. Sync to KiCad to update ${KOBEE_*} values.")
        except ProjectDataConflictError:
            self.editor.resolve_project_data_conflict(self)
        except (OSError, ValueError, ProjectDataRecoveryError) as error:
            wx.MessageBox(str(error), "Could not save Project Data", wx.OK | wx.ICON_ERROR, self)

    def _add_custom(self, scope):
        dialog = FieldDefinitionDialog(self, scope)
        try:
            if dialog.ShowModal() != wx.ID_OK: return
            definition = dialog.definition()
            current = self.collect()
            fields = current.local_project_fields if scope == "project" else current.local_revision_fields
            if any(item.key == definition.key for item in fields_for(scope, current, self.catalog, include_hidden=True)):
                raise ValueError("A {} field already uses {}".format(scope, definition.key))
            if scope == "project":
                current = ProjectData(**{**current.__dict__, "local_project_fields": fields + (definition,)})
            else:
                current = ProjectData(**{**current.__dict__, "local_revision_fields": fields + (definition,)})
            self.editor.save_project_data(current); self.reload(current, self.catalog)
        except ProjectDataConflictError:
            self.editor.resolve_project_data_conflict(self)
        except (ValueError, OSError, ProjectDataRecoveryError) as error:
            wx.MessageBox(str(error), "Could not add field", wx.OK | wx.ICON_ERROR, self)
        finally:
            dialog.Destroy()

    def _remove_reusable(self, scope):
        choices = [item for item in self.catalog.reusable_fields if item.scope == scope and item.field_id not in self.project_data.excluded_reusable_field_ids]
        if not choices: return
        picker = wx.SingleChoiceDialog(self, "Select a reusable field to remove from this project", "Remove reusable field", [item.label for item in choices])
        try:
            if picker.ShowModal() != wx.ID_OK: return
            selected = choices[picker.GetSelection()]
            current = ProjectData(**{**self.collect().__dict__, "excluded_reusable_field_ids": self.project_data.excluded_reusable_field_ids + (selected.field_id,)})
            self.editor.save_project_data(current); self.reload(current, self.catalog)
        except ProjectDataConflictError:
            self.editor.resolve_project_data_conflict(self)
        except (OSError, ValueError, ProjectDataRecoveryError) as error:
            wx.MessageBox(str(error), "Could not remove reusable field", wx.OK | wx.ICON_ERROR, self)
        finally:
            picker.Destroy()

    def _save_reusable(self, scope):
        local = self.project_data.local_project_fields if scope == "project" else self.project_data.local_revision_fields
        if not local:
            wx.MessageBox("Add a local custom field first.", "Reusable field", wx.OK | wx.ICON_INFORMATION, self)
            return
        picker = wx.SingleChoiceDialog(self, "Select a local field to reuse in every project", "Save reusable field", [item.label for item in local])
        try:
            if picker.ShowModal() != wx.ID_OK: return
            field = local[picker.GetSelection()]
            if any(item.key == field.key and item.scope == field.scope for item in self.catalog.reusable_fields):
                raise ValueError("A reusable {} field already uses {}".format(scope, field.key))
            catalog = ProjectDataCatalog(
                global_fields=self.catalog.global_fields,
                reusable_fields=self.catalog.reusable_fields + (field,),
                global_values=self.catalog.global_values,
                hidden_default_field_ids=self.catalog.hidden_default_field_ids,
            )
            current = self.collect()
            if scope == "project":
                current = ProjectData(**{**current.__dict__, "local_project_fields": tuple(item for item in local if item.field_id != field.field_id)})
            else:
                current = ProjectData(**{**current.__dict__, "local_revision_fields": tuple(item for item in local if item.field_id != field.field_id)})
            self.editor.project_data_catalog_store.save(catalog)
            self.editor.project_data_catalog = catalog
            self.editor.save_project_data(current)
            self.reload(current, catalog)
        except ProjectDataConflictError:
            self.editor.resolve_project_data_conflict(self)
        except (OSError, ValueError, ProjectDataRecoveryError) as error:
            wx.MessageBox(str(error), "Could not save reusable field", wx.OK | wx.ICON_ERROR, self)
        finally:
            picker.Destroy()

    def _selected_checkpoint(self):
        index = self.history.GetSelection()
        return self.project_data.revisions[index] if 0 <= index < len(self.project_data.revisions) else None

    def _restore_selected(self, event=None):
        checkpoint = self._selected_checkpoint()
        if checkpoint is None: return
        current = self.project_data.restore_to_draft(checkpoint.revision_id)
        try:
            self.editor.save_project_data(current); self.reload(current, self.catalog)
        except ProjectDataConflictError:
            self.editor.resolve_project_data_conflict(self)
        except (OSError, ValueError, ProjectDataRecoveryError) as error:
            wx.MessageBox(str(error), "Could not restore revision", wx.OK | wx.ICON_ERROR, self)

    def _view_selected(self, event=None):
        checkpoint = self._selected_checkpoint()
        if checkpoint is None:
            return
        fields = {field.field_id: field for field in fields_for("revision", self.project_data, self.catalog, include_hidden=True)}
        lines = ["Created: {}".format(checkpoint.created_at), ""]
        for field_id, value in checkpoint.values.items():
            field = fields.get(field_id)
            label = field.label if field is not None else field_id
            display = field.format_value(value) if field is not None else str(value)
            lines.append("{}: {}".format(label, display))
        wx.MessageBox("\n".join(lines), "Revision checkpoint details", wx.OK | wx.ICON_INFORMATION, self)

    def _delete_selected(self, event=None):
        checkpoint = self._selected_checkpoint()
        if checkpoint is None: return
        if wx.MessageBox("Delete this immutable revision checkpoint? This cannot be undone.", "Delete revision", wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self) != wx.YES:
            return
        try:
            current = self.project_data.delete_revision(checkpoint.revision_id)
            self.editor.save_project_data(current); self.reload(current, self.catalog)
        except ProjectDataConflictError:
            self.editor.resolve_project_data_conflict(self)
        except (OSError, ValueError, ProjectDataRecoveryError) as error:
            wx.MessageBox(str(error), "Could not delete revision", wx.OK | wx.ICON_ERROR, self)

    def _copy_token(self, event=None):
        selection = self.variable_list.GetStringSelection()
        if not selection: return
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(selection)); wx.TheClipboard.Close()

    def _preview_sync(self, event=None):
        try:
            project_data = self.collect()
            existing = self.editor._file_text_variables()
            generated = generated_variables(project_data, self.catalog)
            merged, _ = merge_kicad_variables(existing, generated, project_data.managed_variable_names)
            changes = []
            for name in sorted(set(existing) | set(merged)):
                before, after = existing.get(name), merged.get(name)
                if before == after:
                    continue
                if after is None:
                    changes.append("Remove ${}".format(name))
                elif before is None:
                    changes.append("Set ${{{}}} = {}".format(name, after))
                else:
                    changes.append("Update ${{{}}}: {} → {}".format(name, before, after))
            text = "No KiCad project-variable changes are pending." if not changes else "\n".join(changes)
            wx.MessageBox(text, "KiCad sync preview", wx.OK | wx.ICON_INFORMATION, self)
        except (ValueError, TypeError) as error:
            wx.MessageBox(str(error), "Could not preview KiCad changes", wx.OK | wx.ICON_ERROR, self)

    def _mark_dirty(self, event):
        self._dirty = True
        self._set_status("Unsaved changes")
        event.Skip()

    def _show_help(self, event=None):
        wx.MessageBox(
            "Global fields are configured in Settings and export as ${KOBEE_GLOBAL_*}.\n\n"
            "Project fields describe this PCB and export as ${KOBEE_PROJECT_*}.\n\n"
            "A revision checkpoint permanently records the revision draft and exports ${KOBEE_REVISION}, ${KOBEE_HARDWARE_VERSION}, and related release values. Restore copies an older checkpoint into a new draft; it never changes history.\n\n"
            "Use the Variables list to copy tokens into a Kobee variable label, PCB text, schematic text, or drawing sheet.",
            "How Project Data works", wx.OK | wx.ICON_INFORMATION, self,
        )

    def _recover_bad_record(self, event=None):
        if wx.MessageBox(
            "Kobee will copy the unreadable record beside the project, then create a new empty kobee-project.json. Continue?",
            "Recover Project Data", wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self,
        ) != wx.YES:
            return
        try:
            backup = self.editor.recover_project_data()
            self.reload(self.editor.project_data, self.editor.project_data_catalog)
            wx.MessageBox("The unreadable record was copied to:\n{}".format(backup), "Project Data recovered", wx.OK | wx.ICON_INFORMATION, self)
        except ProjectDataConflictError:
            self.editor.resolve_project_data_conflict(self)
        except (OSError, ValueError, ProjectDataRecoveryError) as error:
            wx.MessageBox(str(error), "Could not recover Project Data", wx.OK | wx.ICON_ERROR, self)

    def _import_record(self, event=None):
        chooser = wx.FileDialog(
            self, "Import Project Data record", wildcard="Project Data JSON (kobee-project.json)|kobee-project.json|JSON files (*.json)|*.json",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        )
        try:
            if chooser.ShowModal() != wx.ID_OK:
                return
            imported = self.editor.import_project_data_record(chooser.GetPath())
            self.reload(imported, self.editor.project_data_catalog)
            wx.MessageBox("Project Data was imported. Sync to KiCad when you are ready to apply its variables.", "Project Data imported", wx.OK | wx.ICON_INFORMATION, self)
        except ProjectDataConflictError:
            self.editor.resolve_project_data_conflict(self)
        except (OSError, ValueError, ProjectDataRecoveryError) as error:
            wx.MessageBox(str(error), "Could not import Project Data", wx.OK | wx.ICON_ERROR, self)
        finally:
            chooser.Destroy()


class ProjectDataSettingsPage(FieldFocusScroll, wx.ScrolledWindow):
    """Global catalog and visibility controls embedded in Settings."""

    def __init__(self, parent, catalog_store):
        super().__init__(parent, style=wx.VSCROLL | wx.TAB_TRAVERSAL | wx.BORDER_NONE)
        self.catalog_store = catalog_store
        self.catalog_error = None
        try:
            self.catalog = catalog_store.load()
        except (OSError, TypeError, ValueError, ProjectDataRecoveryError) as error:
            self.catalog = ProjectDataCatalog.empty()
            self.catalog_error = str(error)
        self.SetScrollRate(0, 12); self.root = wx.BoxSizer(wx.VERTICAL); self.SetSizer(self.root)
        self.visibility_controls = {}; self.global_controls = {}; self._notes = []
        self.Bind(wx.EVT_SIZE, self._on_size)
        self._build()

    def _build(self):
        self.root.Clear(True); self.visibility_controls = {}; self.global_controls = {}
        self._notes = []
        heading = styled_text(self, "Project Data", scale=1.9, weight="medium")
        self.root.Add(heading, 0, wx.LEFT | wx.RIGHT | wx.TOP, 20); self.root.AddSpacer(8)
        note = self._note("Define values shared by all projects, reusable project/revision fields, and which default fields appear in Project Data.")
        self.root.Add(note, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 24)
        if self.catalog_error:
            warning = self._note(
                "The global Project Data catalog could not be read safely. It has not been changed. Use Settings → Data & backup → Data health to make a recovery copy, then repair or remove the unreadable file before editing this page.\n\n{}".format(self.catalog_error),
            )
            self.root.Add(warning, 0, wx.ALL, 24)
            _theme_rebuilt_controls(self)
            self._fit()
            return
        self._section("Default field visibility")
        # Plain rows wrap into as many columns as the window has room for.
        defaults = FieldFlow(3)
        for field in DEFAULT_FIELDS:
            control = ThemedCheckBox(self, label=field.label, value=field.field_id not in self.catalog.hidden_default_field_ids)
            defaults.add_field(styled_text(self, ""), control); self.visibility_controls[field.field_id] = control
        self.root.Add(defaults, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 24)
        self._catalog_fields("Global values", "global")
        self._catalog_fields("Reusable fields", "reusable")
        _theme_rebuilt_controls(self)
        self._fit()

    def _note(self, text):
        note = styled_text(self, text, "muted")
        self._notes.append((note, text))
        return note

    def _section(self, title):
        self.root.Add(styled_text(self, title, scale=1.2, weight="medium"), 0, wx.LEFT | wx.RIGHT, 24)
        self.root.AddSpacer(10)

    def _fit(self):
        width = self.GetClientSize().width
        for note, text in self._notes:
            set_wrapped_label(note, text, max(180, min(660, width - 48)))
        self.SetVirtualSize(wx.Size(max(1, width), max(1, self.GetVirtualSize().height)))
        self.Layout(); self.FitInside(); self.Layout()

    def _on_size(self, event):
        self._fit()
        event.Skip()

    def _catalog_fields(self, title, kind):
        self._section(title)
        fields = fields_for("global", ProjectData.empty(), self.catalog, include_hidden=True) if kind == "global" else self.catalog.reusable_fields
        if kind == "global":
            grid = FieldFlow()
            for field in fields:
                control = _control(self, field, self.catalog.global_values.get(field.field_id, field.default_value))
                grid.add_field(styled_text(self, field.label, "muted", 0.93), control, field.field_type == "multiline")
                self.global_controls[field.field_id] = (field, control)
            self.root.Add(grid, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 24)
        else:
            self.reusable_list = ThemedListBox(
                self, choices=[field.label for field in fields],
                details=["{} · ${}".format(field.scope, field.key) for field in fields],
            )
            self.reusable_list.SetMinSize(wx.Size(-1, 110))
            self.root.Add(self.reusable_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 24)
        self.root.AddSpacer(10)
        actions = wx.BoxSizer(wx.HORIZONTAL)
        actions.Add(ThemedActionButton(self, "Add {} field…".format("global" if kind == "global" else "reusable"), lambda kind=kind: self._add_field(kind)), 0, wx.RIGHT, 7)
        if kind == "reusable":
            actions.Add(ThemedActionButton(self, "Delete selected…", self._delete_reusable), 0)
        self.root.Add(actions, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 24)

    def _add_field(self, kind):
        scope = "global"
        if kind == "reusable":
            picker = wx.SingleChoiceDialog(self, "Where should this reusable field appear?", "Reusable field scope", ("Project details", "Revision draft"))
            try:
                if picker.ShowModal() != wx.ID_OK: return
                scope = "project" if picker.GetSelection() == 0 else "revision"
            finally:
                picker.Destroy()
        dialog = FieldDefinitionDialog(self, scope, reusable=kind == "reusable", title="Add {} field".format(kind))
        try:
            if dialog.ShowModal() != wx.ID_OK: return
            definition = dialog.definition()
            existing = tuple(DEFAULT_FIELDS) + self.catalog.global_fields + self.catalog.reusable_fields
            if any(field.key == definition.key and field.scope == definition.scope for field in existing):
                raise ValueError("This scope already has a field using {}".format(definition.key))
            if kind == "global":
                self.catalog = ProjectDataCatalog(
                    global_fields=self.catalog.global_fields + (definition,), reusable_fields=self.catalog.reusable_fields,
                    global_values=self.catalog.global_values, hidden_default_field_ids=self.catalog.hidden_default_field_ids,
                )
            else:
                self.catalog = ProjectDataCatalog(
                    global_fields=self.catalog.global_fields, reusable_fields=self.catalog.reusable_fields + (definition,),
                    global_values=self.catalog.global_values, hidden_default_field_ids=self.catalog.hidden_default_field_ids,
                )
            self._build()
        except ValueError as error:
            wx.MessageBox(str(error), "Could not add field", wx.OK | wx.ICON_ERROR, self)
        finally:
            dialog.Destroy()

    def _delete_reusable(self, event=None):
        index = self.reusable_list.GetSelection()
        if not 0 <= index < len(self.catalog.reusable_fields): return
        if wx.MessageBox("Remove this reusable field from the global catalog? Existing project data is preserved.", "Remove reusable field", wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING, self) != wx.YES:
            return
        fields = list(self.catalog.reusable_fields); del fields[index]
        self.catalog = ProjectDataCatalog(
            global_fields=self.catalog.global_fields, reusable_fields=tuple(fields), global_values=self.catalog.global_values,
            hidden_default_field_ids=self.catalog.hidden_default_field_ids,
        ); self._build()

    def save(self):
        if self.catalog_error:
            return
        global_values = dict(self.catalog.global_values)
        for field_id, (field, control) in self.global_controls.items():
            global_values[field_id] = field.validate_value(_field_value(control, field))
        hidden = tuple(field_id for field_id, control in self.visibility_controls.items() if not control.GetValue())
        self.catalog = ProjectDataCatalog(
            global_fields=self.catalog.global_fields, reusable_fields=self.catalog.reusable_fields,
            global_values=global_values, hidden_default_field_ids=hidden,
        )
        self.catalog_store.save(self.catalog)
        return self.catalog
