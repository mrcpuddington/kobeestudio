# Kobee Studio roadmap

This page lists plans, not promises, and nothing here has a date. For finished work, see the [changelog](CHANGELOG.md).

## Now

- Get the latest version into KiCad's own catalogue.
- Fix the small problems left after 1.6.0.

## Next

- **Language support.** Use Kobee Studio in languages other than English, with a language choice in Settings. The plan is to start with the app, then the manual.
- Turn the text around inside a connector label. [#43](https://github.com/mrcpuddington/kobeestudio/issues/43)
- Tidy and redraw the built-in symbols. [#19](https://github.com/mrcpuddington/kobeestudio/issues/19)
- Warn when text, lines or gaps are too small to print, or too close to pads, holes and board edges.
- Test KiCad 11 and more Linux versions.
- Check copper and solder mask artwork on manufactured boards, and share photos of the results.

## Later

### Connectors and parts

- Connectors with two rows.
- Pinout tables.
- Lines that join a label to a pin or part.

### Many labels at once

- Make a set of labels from a list or CSV file.
- Restyle several labels together.
- Update placed labels when a project value or net name changes.

### Styles and sharing

- Keep a project's fonts, symbols and styles together so they are easier to share.
- Style packs made by the community, with clear licences and credits.

### Codes

- Data Matrix and more barcode types.
- A choice of QR error correction.

## Ideas to explore

These need more thought, and may not happen.

- A larger workspace for arranging several pieces of artwork together.
- Suggested label positions that avoid pads, tracks and other artwork. You would always review them first.
- Finding connectors, switches and test points that have no label.

## How we choose

A new feature should:

1. make a real board clearer, safer or quicker to label
2. stay editable, and use normal KiCad shapes
3. match its preview when printed
4. work on Windows, macOS and Linux.

## Have your say

The most useful thing you can share is a real job that is slow or awkward today. [Suggest a feature](https://github.com/mrcpuddington/kobeestudio/issues/new/choose), or tell us which language you would like and whether you could help translate it.
