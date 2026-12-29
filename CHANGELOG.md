# Changelog

## 1.6.0 - 2026-12-30

1.6.0 is the current stable release for KiCad 10. The release ZIP is available
through GitHub. KiCad's own catalogue follows its separate review process.
See the [release notes](docs/releases/1.6.0-notes.md) and
[GitHub release](https://github.com/mrcpuddington/kobeestudio/releases/tag/v1.6.0).

- New look for the whole app in light and dark, matching the new Kobee design.
  Each tool shows its main settings first, with the rest in sections that
  summarise their current values. The preview sits on a neutral board.
- The preview has the same near-black background in the light and dark themes.
- New blue Kobee icon in the KiCad toolbar, the Plugin and Content Manager, the
  macOS Dock, the Windows taskbar and the app itself, replacing the bee.
- Settings, Project Data, Board cleanup and every pop-up window use the same
  design and fit small windows. Project Data actions are now in the footer.
- Messages, questions and name prompts use the same design. Escape answers them
  with the choice that changes nothing.
- Tab and Shift+Tab move through every control, not only text boxes.
- Escape now closes Settings without saving.
- On Windows, menus and scrollbars follow Kobee Studio's own light or dark
  setting. Lists open directly below their field.
- Fixed placing artwork being refused, and Kobee Studio then freezing, when
  Windows reused the process number of an earlier window. Error details now go to
  `kobeestudio-errors.log` in the Kobee Studio data folder.
- Text longer than 600 characters pauses the live preview instead of stopping the
  window after every change. It can still be placed.
- Editing a component callout or array keeps its opening over the component. It
  used to move when the text or size changed.
- Component presets use the chosen measurement unit.
- A number that cannot be read, or is out of range, changes back to the one in use
  when you leave its field.
- Removing silkscreen now says that it also hides KiCad's reference and value text.
- On macOS, scrollbars, hint text and fields follow Kobee Studio's own light or
  dark setting instead of the system's.
- On Linux, label text shows as soon as the window opens, a reopened variable label
  is no longer faint, and the window comes back in front of KiCad after a Settings
  change. File windows open in the home folder instead of the plugin's own folder,
  which KiCad deletes on every update.
- On Linux, profiles, symbols, fonts, presets and settings saved by 1.5.20 or
  earlier in `~/kobee-studio` are copied to `~/.config/kobee-studio` the first time
  this version opens.
- The Designators guidance is readable, and Settings and Convert PNG fit all their
  content at the smallest size.
- The README and the Plugin and Content Manager name the packages Ubuntu and Debian
  need first.
- The About page in Settings links to the Kobee Studio website, the manual, the issue
  list and the source code.
- Updating artwork keeps its current board position, rotation and lock state if
  it was changed while Kobee Studio was open. If the original was deleted, Kobee
  Studio now says so and offers to place the design as new artwork.
- Opening Variables no longer logs a KiCad warning or shows the previous tool's
  artwork. Invalid templates are explained beside the preview.
  [#42](https://github.com/mrcpuddington/kobeestudio/issues/42)
- Overlapping strokes in variable and script fonts are merged, which removes the
  gaps seen in some Google Fonts.
  [#41](https://github.com/mrcpuddington/kobeestudio/issues/41)
- Outlines keep clear of the text at every thickness. Left- and right-aligned
  labels and all connector labels now grow outward instead of letting the border
  cover the text, and thick borders no longer distort small rounded corners.
  Outlined connector labels become larger by the border width when next updated.
- Tab and Flag shapes no longer cut into the text. They now leave room for their
  own step or notch, so these labels become larger when next updated.
- Other shapes no longer cut into the text of tall or multi-line labels. A label
  grows only when its text would be cut; all others keep their size.
- Component callout and array shapes no longer cross the component's clear area.
  They too grow only when needed.
- Outlined Skew left and Skew right labels no longer draw a stray line past the
  left corner. Rounded and Chamfered ends draw correctly on narrow or short labels.
- Connector Overlay works straight away at small pin spacings. Choosing 1.5 mm or
  less used to stop with an error until the text and pin openings were reduced by
  hand. They now fit the spacing, and return to the chosen size when there is room.
- Opening Connector Overlay from a selected connector sizes the opening to clear
  large terminal pads and the corners of square pin 1 pads, which 2 mm did not
  cover, and fits tall letters in net names.
- The preview draws outlines at their real width instead of one thin line.
- On Windows, clicking the toolbar button again brings an open Kobee Studio window
  in front of KiCad, and pasted text keeps its line breaks visible.
- A Google font with one style is ticked for you when installing, and a message
  says so when nothing was ticked. The reset warning lists every kind of data it
  removes, and the connector height hint follows the chosen unit.
- Added 3.00, 3.96, 4.20, 7.50 and 7.62 mm to the connector pitch list.
  [#40](https://github.com/mrcpuddington/kobeestudio/issues/40)
- Characters missing from a typeface are named instead of silently left out.
- Text formatting no longer removes brackets or slashes around a label such as
  `(NC)`, works in Variables, and draws rounded overlines at every weight.
- Variables now warns when a project value is missing or empty.
- Reopening a wide-pitch connector keeps its text height instead of shrinking it
  to the 2.54 mm limit.
- Guidance text wraps to its panel, numbers sit centred in their fields, and
  controls that had no effect in a tool are hidden.
- Buttons act only on a complete click. Closing a message could previously make
  the next click trigger the button used before it, including Board cleanup.
- Ctrl+Enter now places artwork on macOS, and the shortcut no longer syncs
  Project Data.
- The PNG conversion window shows its sliders and preview key in full, and the
  rotate handle stays visible for graphics with blank margins.
- Restoring an empty backup file no longer erases your data. Damaged and
  password-protected backups now show a message instead of failing silently, and
  every backup Kobee creates can be restored.
- The pin 1 marker no longer runs into the pin 1 label. Enclosure sizes are
  unchanged.
- Install wxPython on macOS when KiCad uses a Python without it, and show a
  message if it is still unavailable.
  [#38](https://github.com/mrcpuddington/kobeestudio/issues/38)
- Fixed launching on Linux when the plugin environment cannot see the system
  wxPython, and store window state under the XDG config directory. Thanks to
  @omrfrkmll. [PR #39](https://github.com/mrcpuddington/kobeestudio/pull/39)
- Fixed Project Data and its Settings page creating grouped controls with the
  wrong parent, which triggered wxWidgets warnings on Windows.
- Fixed a false FontTools error for valid OpenType version 1 name tables with
  language metadata, while retaining diagnostics for incorrect offsets.
- Allow artwork edits on Windows with KiCad 10.0.6 when KiCad removes duplicate
  or redundant collinear polygon vertices. Keep the original if the replacement
  geometry changes. Thanks to Lucas Pfennig (@mrred2k) for diagnosing the failure,
  contributing the fix and testing Undo on Windows.
  [PR #36](https://github.com/mrcpuddington/kobeestudio/pull/36)
- Windows: opening Settings a second time no longer freezes Kobee Studio.
- Windows: Kobee Studio opens again after it was closed by force or crashed.
- Windows: text is drawn sharply when display scaling is above 100%.
- The Settings window fits the screen, so its buttons stay visible at 150%
  display scaling.
- New artwork drops with one click instead of picking itself up again.
- Clicking a field in Project Data no longer scrolls the page away from it.
- Hints and preview messages stay wrapped after the page changes, and the Add
  component preset window shows its values in full.
- Buttons no longer stay grey after the window they opened is closed.
- In the dark theme, search hints and the Load profile label are readable.
  Escape closes the Load profile window.
- An SVG with an incomplete path now shows a message, and an empty backup is
  explained in plain words.

## 1.5.20 - 2026-11-07

See the [release notes](docs/releases/1.5.20-notes.md) and
[GitHub release](https://github.com/mrcpuddington/kobeestudio/releases/tag/v1.5.20).

- Added a Windows KiCad 10.0.6 workaround that verifies a replacement artwork
  footprint before removing the original in the same undoable operation.
- Prefilled connector overlays from the net names and geometry of a selected
  straight, evenly spaced row of numbered pads.
- Added square and rounded-square individual pin openings. Older overlays
  retain their round pin openings.
- Fixed Data Health incorrectly flagging a valid refreshed Google Fonts catalogue
  as oversized, while retaining bounded catalogue and individual-record checks.

- Follow-up hardening: ignore late background results after dialogs close,
  stop timers throughout the dialog tree, preserve unsaved artwork forms and
  project drafts across Settings/library rebuilds, keep appearance consistent
  until reopening, and allow preference saves when optional Project Data UI
  cannot load.
- Added responsive font columns, scrollable asset/backup pages, and button
  sizing that follows changing action labels, readable native group headings,
  and placement-button repainting when preview validation succeeds.
- Fixed a Variables status-message formatting exception and made the test
  runner fail on otherwise-unhandled wx event-handler exceptions.
- Added nine placement anchors with an origin marker in the preview, independent
  overline and underline controls, and optional KiCad-style `_{...}` / `^{...}`
  text formatting. Scoped `~{...}` and `!{...}` decorate individual text groups.
- Fixed hidden footprint fields with invalid zero text dimensions, which
  prevented native KiCad position edits from being saved. New artwork and
  artwork regenerated through Kobee now use valid field dimensions.
- Compacted inverted artwork across scanline corners, splits and joins without
  changing its material coverage. The 32-pin native-edit regression case drops
  from 3,912 footprint polygons to 379, eliminating its reproduced edit stall.
- Guarded transactions on KiCad 10.0.0–10.0.6 when Schematic Editor is open to
  avoid upstream crash #24966; close Schematic Editor or upgrade before retrying.
- Improved compact-window navigation, scrollable Settings, font-list browsing,
  keyboard library selection, preview validation, and cleanup rollback. CI and
  release checks now run the complete suite with a native wx runtime.
- Fixed PCM ZIP creation for resources restored with pre-1980 timestamps.
- Fixed IPC polygon serialization so KiCad receives real point geometry rather
  than empty polygon shells, and made designator geometry plus native-reference
  visibility one atomic source-footprint update.
- Added a final Labels → Variables tab for reusable global/project multi-line
  templates that preview `.kicad_pro` values while retaining native `${NAME}`
  expressions in KiCad footprint text for dynamic resolution.
- Made the Designators editor track KiCad's selection automatically and keep
  Apply visible in every Designators section.
- Gave bulk designator footprints unique identities and verify their committed
  geometry before hiding any native reference field.
- Added a searchable Google Fonts library with selectable faces, offline installed fonts, verified downloads, and missing-face recovery.
- Added global/project graphics and component preset libraries, safe broad SVG import, live PNG tracing, and transformable imported-graphic artwork.
- Generalized connector overlays across common pitches and custom pitch values while preserving existing 2.54 mm artwork.
- Added transactional KiCad Board Tools and External Plugin actions for designator generation/removal and safe two-sided footprint silkscreen cleanup.
- Added a main-window, selection-aware designator editor with live first-reference preview, selected/whole-board scopes, partial-IPC rollback checks, all-semantic-field cleanup, and idempotent exact-anchor updates.
- Bundled the complete Google Fonts catalog, retained actual family licence files, and added repair of missing faces without changing saved renderer identities.
- Added lazy Google Font face previews rendered through the PCB polygon pipeline, with a bounded offline cache reused by installation so browsing never loads the whole catalog or downloads a face twice.
- Added searchable graphics, four-corner rotated transforms, synchronized aspect-locked dimensions, and reopenable asynchronous PNG tracing.
- Added live custom-pitch limits with correct millimetre/mil conversion and extended numeric wheel guards to every new dialog.
- Fixed responsive editor resizing and prevented mouse-wheel scrolling from changing numeric inputs on macOS and Windows.

## 1.4.1 - 2026-08-09

- Hardened the KiCad 10 IPC editor on Windows by removing re-entrant control events and silencing renderer output that could block KiCad's captured process stream.
- Reduced launch and editing stalls by coalescing preview updates, caching repeated geometry, and keeping zoom, pan, and resize work lightweight.
- Fixed multiline editing for large pin headers and component arrays, QR readable-text toggles, label editing, and component-array row alignment.
- Preserved the same artwork and placement behavior on macOS while expanding Windows stress coverage across every artwork tool and output layer.

## 1.3.3 Beta - 2026-08-05

- Beta build for testing the KiCad 10 IPC path while `1.2.1` remains the stable release.
- Fixed the main Windows stability issues around install, launch, preview refresh, placement, and cleanup after interrupted sessions.
- Improved editor responsiveness by coalescing preview work, reducing startup delay, and avoiding repeated geometry rebuilds during numeric edits.
- Fixed artwork placement and editing so new items attach to KiCad's move cursor, existing items keep their identity, and pin-count edits preserve label text.
- Made live preview updates more reliable across labels, headers, arrays, component callouts, QR codes, and machine-code artwork controls.
- Cleaned up pin-header spacing behavior and labels so the advanced controls are easier to understand and reflect the generated result more accurately.
- Changed the default QR payload to the Kobee Studio GitHub repository.

## 1.3.1 — 2026-08-04

- Applied Kobee Studio process and window branding to the external IPC editor.
- Added a stable Windows AppUserModelID so the taskbar identifies the editor as Kobee Studio rather than Python.
- Replaced the generic Python Dock icon on macOS with the original high-resolution Kobee Studio artwork without adding another runtime dependency.
- Confirmed that KiCad validates the IPC manifest, installs the isolated Python environment and registers the toolbar action after first-run setup completes.

## 1.3.0 — 2026-08-04

- Migrated the plugin entry point and board-placement adapter to KiCad's supported IPC API while keeping 1.2.x artwork editable.
- Added optional underlines beneath main label text, exported as real KiCad geometry for filled, inverted, outline and container-free labels.
- Added forward-slash and backslash shortcuts to the label character controls.
- Added optional human-readable text beneath QR codes and Code 128 barcodes. The displayed line is editable independently from the encoded payload.
- Adopted the package identifier `com.github.mrcpuddington.kobeestudio`.
- Rebuilt the PCM archive around the official IPC package layout, with the plugin manifest directly under `plugins/`, a 64 × 64 catalog icon, bundled licences and KiCad schema-valid metadata.
- Completed IPC create, reopen, update and undo testing on KiCad 10 for macOS. Windows IPC validation remains a follow-up before the official Plugin and Content Manager submission.

## 1.2.1 — 2026-08-03

- Added an always-visible **Need help?** button in the top-right of the editor. It opens the Kobee Studio documentation hub for installation help, tutorials and tool guides without interrupting the artwork workflow.

## 1.2.0 — 2026-08-03

- Made every new artwork mode begin with a useful, renderable starting design instead of an empty or invalid configuration. The 2.54 mm header tool now starts with four `Pin 1`–`Pin 4` labels, vertical orientation, pins on the left and a continuous plug opening.
- Reordered the workspace so **Artwork type** comes before layer choice, and made the advanced-settings switch permanently available above the scrolling settings area.
- Clarified that each placed artwork item belongs to one KiCad layer. To use matching artwork on another layer, duplicate the item and change its layer rather than accidentally emitting it on every layer.
- Validated the KiCad 10 release workflow on both macOS and Windows. Linux testing remains the next platform-compatibility task.

## 1.1.0 — 2026-08-03

This release is mostly about making it easier to build more complete board graphics without making the editor harder to use.

- Added component callouts for common passive sizes, LEDs, tactile switches and custom component envelopes. The component stays clear while the label, icon and container are built around it.
- Added vertical and horizontal component arrays for repeated LEDs or other parts, with editable spacing and one label per component.
- Added title-and-subtitle labels, with the subtitle following the main typeface by default and an optional typeface override when a different look is wanted.
- Reworked the editor into a calmer workspace with a live preview, always-visible layer choice, a scrollable settings area and basic/advanced controls.
- Simplified the tactile-switch callout to one clean rounded enclosure rather than separate cut-outs around the legs.
- Added an editable Kobee Studio showcase board and refreshed the repository artwork to cover labels, symbols, component callouts, connector overlays, QR codes, barcodes and multilayer graphics.
- Kept the existing label, symbol, header, QR and barcode workflows intact while making new artwork start from the everyday label tool.

## 1.0.0 — 2026-08-02

- Released the first packaged Kobee Studio milestone for KiCad 10, tested on macOS with Windows and Linux validation still planned.
- Added parametric labels with filled, inverted, and outline appearances; asymmetric padding; rounded, pill, pointer, flag, tab, chamfer, hexagon, and independently styled ends.
- Added searchable libraries of common PCB labels and original electrical, warning, control, interface, and polarity symbols, including standalone icon artwork.
- Added configurable single-row 2.54 mm header overlays with per-pin labels, four orientations, detailed connector/text spacing, optional openings, and independent long-edge styles.
- Added QR Code and Code 128 generation with payload validation, fabrication-aware sizing, protected quiet zones, compact barcode defaults, rounded QR frames, adjustable extra frame spacing, and optional knockout footer text.
- Fixed icon-and-text assembly alignment, font sizing/spacing, inverted artwork knockout geometry, bottom-side mirroring, live-preview painting, editor reopening, and growing-dialog layout issues.
- Added KiCad footprint parsing, six-layer Gerber export, geometry, settings, picker, icon-complexity, QR, barcode, and pin-header regression coverage.
- Bundled the pure-Python runtime dependencies and retained all upstream licences and KiBuzzard attribution for a self-contained PCM installation.

## 0.4.0-dev — 2026-08-02

- Renamed the product to **Kobee Studio** across the KiCad plugin, dialog,
  package metadata, generated footprints, documentation, and release package.
- Removed the `legacy/` tree. The renderer, base dialog, fonts, and necessary
  FontTools/svg2mod runtime source now live in clear current module boundaries;
  unneeded upstream documentation, tests, examples, tooling, and stale assets
  are no longer shipped.
- Added a dedicated third-party notice file and retained the FontTools and
  svg2mod licences alongside their runtime source.

## 0.3.0-dev — 2026-08-02

- Added the first usable Silk Studio controls to the Kobee Studio dialog, including every first-generation parametric shape, inverted and outline styles, padding, borders, corner radius, feature size, and direction.
- Added a single-row 2.54 mm pin-header label tool with 1–40 pins, one label per pin, horizontal/vertical orientation, configurable pin-1 end, four rail sides, and an optional pin-1 marker.
- Added independent connector clearance, label padding, and leading/trailing padding controls so larger sockets, shrouds, and plug bodies can reserve more space than an ordinary header.
- Added a shared millimetre artwork renderer and KiCad footprint writer so preview and exported geometry use the same vectors.
- Added versioned pin-header edit data, pin-1 placement anchoring, preview-only clearance guides, and compatibility loading for existing KiBuzzard labels.
- Added geometry, mirroring, parser, payload, and six-layer Gerber coverage for the new Studio label and header paths.
- Corrected Studio font scaling so the requested capital height is the actual generated height in millimetres, and changed the default text padding to a compact KiBuzzard-like 0.4 mm horizontal / 0.2 mm vertical margin.
- Reworked header blocks as one enclosure around the connector and labels: pins can sit on any side, text aligns away from the pins, horizontal labels rotate 90 degrees, and the adjustable plug envelope becomes a real artwork knockout.
- Replaced fragile multi-hole polygon bridges with compact, nested knockout geometry that preserves letters, counters, and connector openings in KiCad's renderer.
- Made header openings optional and selectable as none, one continuous plug opening, or individual pin openings, with adjustable width and continuous end extension. Copper output automatically requires an opening to prevent accidental pin shorts.
- Added **Independent ends** for ordinary labels and **Independent long edges** for header enclosures. A header can make the two pin-side corners and two label-side corners square or subtly rounded in any combination, using the configured corner radius instead of an oversized end cap. Inverted-fill and outline appearances work with every combination.
- Added 16 original PCB-safe built-in icons spanning electrical, polarity, control, warning, indicator, battery, and button symbols, with left, right, icon-only, inverted, outline, and bare-symbol layouts. Input and Output use deliberately opposite arrow directions.
- Added DC centre-negative and negative-polarity symbols, rebuilt the warning triangle with rounded fabrication-safe strokes, corrected the positive symbol to a square `+`, and removed the airflow symbol.
- Added 58 quick labels across power, test, programming, interfaces, signals, and controls. Searchable, categorised visual pickers now preview every quick label and symbol instead of presenting long dropdowns.
- Changed new-label defaults to 1.2 mm text, 0.5 mm vertical padding, and 1.2 mm horizontal padding.
- Promoted the six output layers into an always-visible selector and hid shape parameters that do not apply to the current selection.
- Expanded independently styled label ends with Square, Rounded, Chamfered, Point, and Notch choices.
- Changed the visual asset picker to a compact, high-contrast, single-column list that opens at the top and scrolls vertically without duplicate captions.

## 0.2.0-dev — 2026-08-02

- Added an immutable, versioned Silk Studio composition document with text, icon, shape, guide, and group objects.
- Added deterministic JSON round trips and validation for layers, references, groups, typography, padding, and style values.
- Added a KiCad-independent parametric geometry engine for rectangles, rounded rectangles, pills, pointers, flags, tabs, chamfers, and hexagons.
- Added configurable asymmetric padding, borders, radius clamping, filled/outlined/inverted modes, content measurement, placement, and front-view bottom mirroring.
- Embedded the new composition document alongside legacy settings in generated footprints so the current editor stays compatible during migration.
- Preserved and tagged the working `v0.1.0-dev` baseline before beginning the Silk Studio core.

## 0.1.0-dev — 2026-08-02

- Started Kobee Studio as a maintained fork of KiBuzzard, with original-author attribution retained.
- Added explicit front and bottom output choices for silkscreen, copper, and solder mask.
- Generated bottom labels as B.Cu-owned footprints with a single mirror transform on their selected B.\* layer.
- Rebuilt the macOS preview renderer with deterministic sizing, buffered painting, and a separate bottom-view caption strip.
- Replaced clipboard/simulated-paste placement with direct KiCad board insertion for KiCad 10.0.x.
- Added diagnostics, source-level regression tests, macOS development-install instructions, PCM metadata, and a release checklist.
