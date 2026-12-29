<h1 align="center">
  <img src="docs/images/kobee-studio-logo.png" alt="" width="72" height="72"><br>
  Kobee Studio
</h1>

<p align="center">
  A free, open-source KiCad plugin for labels, symbols, connector names, graphics and codes on circuit boards.
</p>

<p align="center">
  <a href="https://kobee.com.au/studio"><strong>Website</strong></a> ·
  <a href="https://kobee.com.au/tutorials/kobee-studio-docs"><strong>Manual</strong></a> ·
  <a href="#install"><strong>Install</strong></a> ·
  <a href="https://github.com/mrcpuddington/kobeestudio/releases"><strong>Releases</strong></a> ·
  <a href="https://github.com/mrcpuddington/kobeestudio/issues"><strong>Report an issue</strong></a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/kobee-studio-dark.png">
    <img src="docs/images/kobee-studio-light.png" alt="Kobee Studio's Connector Overlay tool, with settings on the left and a preview of a four-pin connector label" width="1000">
  </picture>
</p>

Kobee Studio opens from KiCad's PCB Editor. Pick what you want to make, watch the preview as you change it, then place it on the board. To change it later, select the artwork and open Kobee Studio again.

> **1.6.0 is being tested.** This page describes 1.6.0. The current stable release is [1.5.20](https://github.com/mrcpuddington/kobeestudio/releases/tag/v1.5.20), and KiCad's own catalogue currently offers 1.4.1.

## What's new in 1.6.0

- **A new look** in light and dark. Each tool shows its main settings first and keeps the rest in sections you can open.
- **Labels keep clear of their text.** Outlines, tabs, flags and tall labels no longer cut into the lettering.
- **Better connector labels.** There are more pin spacings to choose from, small spacings work straight away, and openings clear large pads.
- **Safer updates.** Updated artwork keeps its position, rotation and lock state on the board.
- **Clearer messages** for missing characters, empty project values, invalid templates and damaged backups.
- **Many Windows, macOS and Linux fixes**, including freezes, launch problems and blurry text on Windows.

The [changelog](CHANGELOG.md) has the full list.

## What you can make

<p align="center">
  <img src="examples/showcase/renders/kobee-studio-showcase.png" alt="A board showing Kobee Studio labels, symbols, part labels, connector names and codes" width="900">
</p>

This is the [example board](examples/showcase/), which you can open in KiCad.

| Tool | What it makes |
| --- | --- |
| [Labels](https://kobee.com.au/tutorials/kobee-studio-labels-and-artwork) | Text with or without a shape around it, filled or outlined, with an optional symbol or subtitle |
| [Connector Overlay](https://kobee.com.au/tutorials/kobee-studio-header-overlays) | A name for every pin, lined up with a single-row connector |
| [Component Callout and Array](https://kobee.com.au/tutorials/kobee-studio-component-callouts-and-arrays) | A label with a gap for the part it describes, or a set for a row of parts |
| Variables | Labels that use your KiCad project's values, such as the revision |
| Imported Graphic | Your own SVG, or a PNG traced into shapes |
| [QR Code and Barcode](https://kobee.com.au/tutorials/kobee-studio-qr-codes-and-barcodes) | QR codes and Code 128 barcodes |
| Designators and Cleanup | Styled reference designators, and removal of unwanted silkscreen |
| Project Data | Project details and revision history that you can use in labels |

Artwork can go on the silkscreen, copper or solder mask, on the front or back. It is placed as its own footprint made of normal KiCad shapes, separate from your electrical parts.

### Labels

<img src="examples/showcase/renders/kobee-studio-showcase_labels.png" alt="Label shapes and custom ends" width="800">

- Shapes: rectangle, rounded rectangle, circle, pill, pointer, flag, tab, chamfer, hexagon, skewed, or no shape at all.
- Set each end of a label separately, along with padding, border and corner radius.
- Add lines above or below the text, a subtitle, or subscript and superscript.
- Choose which of nine points on the label sits at the placement position.

### Symbols and quick labels

<img src="examples/showcase/renders/kobee-studio-showcase_icons.png" alt="Built-in symbols and ready-made labels" width="800">

Built-in symbols cover power, ground, polarity, battery, warning, input, output, reset, test points and more. Use one on its own, beside text or inside a label. Quick labels give you common names such as GND, +3V3, SDA and RESET in one step.

You can add your own SVG symbols and quick labels, and hide the built-in ones you don't use. See [symbols and libraries](https://kobee.com.au/tutorials/kobee-studio-symbols-and-libraries).

### Connector names

<img src="examples/showcase/renders/kobee-studio-showcase_pinHeaders.png" alt="Pin names beside single-row connectors" width="800">

- Common pin spacings up to 7.62 mm, or enter your own from 0.5 to 20 mm.
- Select a connector first and Kobee Studio fills in its net names, spacing and direction.
- Choose one opening for the plug, or one per pin, and mark pin 1.

Dual-row connectors aren't supported yet.

### Labels around parts

<img src="examples/showcase/renders/kobee-studio-showcase_components.png" alt="Labels around LEDs, a chip and a push button" width="800">

Start from a common part size, such as 0603, SOIC-8 or a 6 mm push button, or enter your own and save it. For a bank of LEDs or switches, Component Array repeats the gap and label at the spacing you set.

### QR codes and barcodes

<img src="examples/showcase/renders/kobee-studio-showcase_QR.png" alt="QR codes with and without frames, and a Code 128 barcode" width="800">

QR codes can be plain, framed, or framed with a footer such as **SCAN ME**. Kobee Studio keeps the clear space around a QR code and sets minimum sizes for both types. You can add readable text underneath.

### Board tools

**Designators** turns KiCad's reference text into styled labels. **Cleanup** removes designators or silkscreen from selected parts or the whole board. These tools change existing footprints, so check what is selected before applying them. One Undo reverses the change.

### Fonts, settings and project details

- Three fonts are built in. You can also use fonts from your computer, or install Google Fonts and use them offline.
- Save a [profile](https://kobee.com.au/tutorials/kobee-studio-profiles-and-backups) for any artwork tool and choose which one loads by default.
- Work in millimetres or mils, and in light or dark.
- Back up your fonts, symbols, profiles and settings to one file, then restore them on another computer.
- Store the project name, revision and other details once, and choose when to send them to KiCad.

## Install

Kobee Studio needs **KiCad 10**. The [install guide](https://kobee.com.au/tutorials/kobee-studio-install) covers each step in more detail.

### On Linux, do this first

Ubuntu and Debian need two system packages before KiCad can start Kobee Studio:

```bash
sudo apt install python3-venv python3-wxgtk4.0
```

Without `python3-venv`, KiCad shows no Kobee Studio button and gives no message.

<details>
<summary>Already installed Kobee Studio without these packages?</summary>

Reinstalling is not enough, because KiCad keeps the incomplete environment it made. Close KiCad, delete that environment, then open KiCad again:

```bash
rm -r ~/.cache/kicad/10.0/python-environments/com.github.mrcpuddington.kobeestudio
```

KiCad needs an internet connection the first time it opens PCB Editor afterwards. The button can take a minute to appear.

If the installation window stops with nothing in its **Details** box, drag it aside. KiCad's question about enabling its API can open behind it. Choose **Yes**.

</details>

### From a downloaded file

This gives you the current stable release, 1.5.20.

1. Download [Kobee-Studio-1.5.20-pcm.zip](https://github.com/mrcpuddington/kobeestudio/releases/download/v1.5.20/Kobee-Studio-1.5.20-pcm.zip). Don't unzip it.
2. In KiCad's main window, open **Plugin and Content Manager** and choose **Install from File…**.
3. Select the ZIP and choose **Apply Pending Changes** if it is shown.

### From KiCad's catalogue

KiCad reviews each update before listing it, so this version can be older. It is currently 1.4.1.

1. In KiCad's main window, open **Plugin and Content Manager**.
2. Select **KiCad official repository** and search for **Kobee Studio**.
3. Choose **Install**, then **Apply Pending Changes**.

### Open it

After installing or updating, quit KiCad completely and open it again.

Open a saved board in PCB Editor, then choose **Tools → External Plugins → Kobee Studio: Create PCB Artwork**, or use the toolbar button.

No button? Wait a minute, then quit KiCad completely, not only PCB Editor, and open it again. If it is still missing, check that **Show Button** is on for **Create PCB Artwork** under **Preferences → Action Plugins**. The manual has more [troubleshooting](https://kobee.com.au/tutorials/kobee-studio-troubleshooting).

<details>
<summary>Kobee's own catalogues</summary>

You can add these in **Plugin and Content Manager → Manage…**. Check the version offered before installing, because they can be behind the GitHub release.

Stable:

```text
https://raw.githubusercontent.com/mrcpuddington/mrcpuddington-kicad-repository/main/repository.json
```

Testing:

```text
https://raw.githubusercontent.com/mrcpuddington/mrcpuddington-kicad-repository/testing/repository.json
```

</details>

### Tested on

| System | 1.6.0 development build |
| --- | --- |
| macOS | KiCad 10.0.5 |
| Windows 11 | KiCad 10.0.5 |
| Ubuntu 26.04 | KiCad 10.0.9 |

## Before you order boards

- Check text size, line widths and the Gerbers against what your board maker can print. See [layers and fabrication](https://kobee.com.au/tutorials/kobee-studio-layers-and-fabrication).
- Scan printed codes at their real size, on the finish you plan to use.
- On KiCad 10.0.0 to 10.0.6, close the Schematic Editor before applying changes. This avoids a KiCad crash.

## Where it came from

Kobee Studio started as a fork of [KiBuzzard](https://github.com/gregdavill/KiBuzzard) by Greg Davill. Typing some words and getting a board label was his work, and this plugin is built on it. I kept wanting other things next to it, such as pin names, labels around parts and QR codes, until it became its own project.

If you only need text labels, KiBuzzard may be all you need. The [comparison](https://kobee.com.au/tutorials/kobee-studio-kibuzzard-comparison) explains the differences, and I wrote about [why I started it](https://kobee.com.au/news/i-outgrew-kibuzzard-kobee-studio).

## Help and contributing

Start with the [manual](https://kobee.com.au/tutorials/kobee-studio-docs). If something is wrong, [report an issue](https://github.com/mrcpuddington/kobeestudio/issues) with a screenshot and your KiCad version.

Fixes, ideas and example boards are welcome. The [contributing guide](https://kobee.com.au/tutorials/kobee-studio-contributing) explains how to help, and the [roadmap](ROADMAP.md) lists ideas for later.

### Contributors

- **[Lucas Pfennig (@mrred2k)](https://github.com/mrred2k)** found why artwork updates were rejected on Windows with KiCad 10.0.6, contributed the fix and tested Undo. [PR #36](https://github.com/mrcpuddington/kobeestudio/pull/36)
- **[@omrfrkmll](https://github.com/omrfrkmll)** fixed launching on Linux and moved its saved window state to the standard folder. [PR #39](https://github.com/mrcpuddington/kobeestudio/pull/39)

### Thanks

Thanks to Greg Davill for KiBuzzard, SparkFun for the original Buzzard, and the contributors to Interactive HTML BOM, FontTools and svg2mod.

## Licence

Kobee Studio is licensed under GPL-2.0-only. It includes MIT-licensed work from KiBuzzard and keeps Greg Davill's copyright and permission notice. See [LICENCE](LICENCE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
