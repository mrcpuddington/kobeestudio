"""Pure layout model for single-row 2.54 mm pin-header label blocks."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from ..version import __version__
from .composition import (
    CompositionDocument,
    DocumentStyle,
    GroupObject,
    GuideObject,
    IconObject,
    Padding,
    Point,
    SHAPE_KINDS,
    ShapeObject,
    ShapeStyle,
    Size,
    TextObject,
    TypographyStyle,
)
from .shape_geometry import Polygon, ShapeGeometry, inset_polygon, polygon_bounds, render_shape, shape_contour, transform_geometry
from .transforms import (
    BOTTOM_COPPER,
    FRONT_COPPER,
    FRONT_SILKSCREEN,
    SUPPORTED_OUTPUT_LAYERS,
    is_bottom,
)


PIN_HEADER_SCHEMA_VERSION = 1
ORIENTATIONS = ("horizontal", "vertical")
PIN1_ENDS = ("start", "end")
LABEL_SIDES = ("above", "below", "left", "right")
OPENING_MODES = ("none", "continuous", "individual")
OPENING_SHAPES = ("pill", "rounded_rectangle", "rectangle")
HEADER_PITCH_CHOICES = (
    "1.00 mm", "1.25 mm", "1.27 mm", "1.50 mm", "2.00 mm", "2.50 mm",
    "2.54 mm", "3.00 mm", "3.50 mm", "3.81 mm", "3.96 mm", "4.20 mm",
    "5.00 mm", "5.08 mm", "7.50 mm", "7.62 mm", "Custom",
)
PIN_LABEL_CLEARANCE_MM = 0.20
PIN1_MARKER_CLEARANCE_MM = 0.10


def maximum_pin_label_height(pitch_mm: float = 2.54) -> float:
    """Largest label height that leaves visible separation at one-pin pitch."""
    _positive("pitch_mm", pitch_mm)
    return max(0.01, float(pitch_mm) - PIN_LABEL_CLEARANCE_MM)


def _positive(name: str, value: float) -> None:
    if not math.isfinite(float(value)) or value <= 0:
        raise ValueError("{} must be greater than zero".format(name))


def _non_negative(name: str, value: float) -> None:
    if not math.isfinite(float(value)) or value < 0:
        raise ValueError("{} must be non-negative".format(name))


@dataclass(frozen=True)
class PinHeaderSpec:
    """Editable parameters for one single-row connector label block."""

    pin_count: int
    pin_labels: Tuple[str, ...]
    pitch_mm: float = 2.54
    orientation: str = "horizontal"
    pin1_end: str = "start"
    label_side: str = "above"
    pad_clearance_mm: float = 2.0
    leading_padding_mm: float = 0.3
    trailing_padding_mm: float = 0.3
    label_padding_mm: float = 0.3
    pin_outer_padding_mm: Optional[float] = None
    pin_to_label_gap_mm: Optional[float] = None
    label_outer_padding_mm: Optional[float] = None
    rail_cross_size_mm: float = 0.0
    opening_mode: str = "none"
    # Continuous opening shape. Individual openings historically used circles.
    opening_shape: str = "pill"
    opening_corner_radius_mm: float = 0.5
    opening_end_padding_mm: float = 0.0
    pin1_marker: bool = True
    shape: str = "rounded_rectangle"
    output_layer: str = FRONT_SILKSCREEN
    style: DocumentStyle = field(default_factory=DocumentStyle)
    schema_version: int = PIN_HEADER_SCHEMA_VERSION
    generator_version: str = __version__
    individual_opening_shape: str = "pill"

    def __post_init__(self) -> None:
        object.__setattr__(self, "pin_labels", tuple(self.pin_labels))
        if self.schema_version != PIN_HEADER_SCHEMA_VERSION:
            raise ValueError("Unsupported pin-header schema: {}".format(self.schema_version))
        if not isinstance(self.pin_count, int) or isinstance(self.pin_count, bool) or self.pin_count < 1:
            raise ValueError("pin_count must be a positive integer")
        if len(self.pin_labels) != self.pin_count:
            raise ValueError("pin label count must match pin_count")
        _positive("pitch_mm", self.pitch_mm)
        if not 0.50 <= float(self.pitch_mm) <= 20.00:
            raise ValueError("pitch_mm must be between 0.50 and 20.00 mm")
        _positive("pad_clearance_mm", self.pad_clearance_mm)
        for name in (
            "leading_padding_mm",
            "trailing_padding_mm",
            "label_padding_mm",
            "opening_end_padding_mm",
            "opening_corner_radius_mm",
            "rail_cross_size_mm",
        ):
            _non_negative(name, getattr(self, name))
        # New controls are deliberately optional in the serialized model so
        # every existing header keeps its former geometry on reopen.
        for name in (
            "pin_outer_padding_mm",
            "pin_to_label_gap_mm",
            "label_outer_padding_mm",
        ):
            value = getattr(self, name)
            if value is not None:
                _non_negative(name, value)
        maximum_height = maximum_pin_label_height(self.pitch_mm)
        if self.style.typography.height_mm > maximum_height:
            raise ValueError(
                "Text height {:.2f} mm is too large for {:.2f} mm pin spacing; "
                "maximum is {:.2f} mm".format(
                    self.style.typography.height_mm, self.pitch_mm, maximum_height
                )
            )
        if self.orientation not in ORIENTATIONS:
            raise ValueError("Unsupported header orientation: {}".format(self.orientation))
        if self.pin1_end not in PIN1_ENDS:
            raise ValueError("Unsupported pin-1 end: {}".format(self.pin1_end))
        if self.label_side not in LABEL_SIDES:
            raise ValueError("Unsupported label side: {}".format(self.label_side))
        if self.orientation == "horizontal" and self.label_side not in ("above", "below"):
            raise ValueError("Horizontal headers require labels above or below")
        if self.orientation == "vertical" and self.label_side not in ("left", "right"):
            raise ValueError("Vertical headers require labels left or right")
        if self.opening_mode not in OPENING_MODES:
            raise ValueError("Unsupported connector opening: {}".format(self.opening_mode))
        if self.opening_shape not in OPENING_SHAPES:
            raise ValueError("Unsupported connector cutout shape: {}".format(self.opening_shape))
        if self.individual_opening_shape not in OPENING_SHAPES:
            raise ValueError("Unsupported pin cutout shape: {}".format(self.individual_opening_shape))
        if self.opening_mode == "individual" and self.pad_clearance_mm > self.pitch_mm:
            raise ValueError(
                "Individual pin openings cannot be wider than the pitch; use a continuous opening"
            )
        if self.shape not in SHAPE_KINDS:
            raise ValueError("Unsupported header shape: {}".format(self.shape))
        if self.output_layer not in SUPPORTED_OUTPUT_LAYERS:
            raise ValueError("Unsupported Kobee Studio output layer: {}".format(self.output_layer))
        if self.output_layer in (FRONT_COPPER, BOTTOM_COPPER) and self.opening_mode == "none":
            raise ValueError("Copper header blocks require a connector opening to avoid shorting pins")
        if not self.generator_version:
            raise ValueError("generator_version cannot be empty")

    def to_dict(self) -> Dict[str, Any]:
        typography = self.style.typography
        shape_style = self.style.shape
        return {
            "schema_version": self.schema_version,
            "generator_version": self.generator_version,
            "pin_count": self.pin_count,
            "pitch_mm": self.pitch_mm,
            "pin_labels": list(self.pin_labels),
            "orientation": self.orientation,
            "pin1_end": self.pin1_end,
            "label_side": self.label_side,
            "pad_clearance_mm": self.pad_clearance_mm,
            "leading_padding_mm": self.leading_padding_mm,
            "trailing_padding_mm": self.trailing_padding_mm,
            "label_padding_mm": self.label_padding_mm,
            "pin_outer_padding_mm": self.pin_outer_padding_mm,
            "pin_to_label_gap_mm": self.pin_to_label_gap_mm,
            "label_outer_padding_mm": self.label_outer_padding_mm,
            "rail_cross_size_mm": self.rail_cross_size_mm,
            "opening_mode": self.opening_mode,
            "opening_shape": self.opening_shape,
            "individual_opening_shape": self.individual_opening_shape,
            "opening_corner_radius_mm": self.opening_corner_radius_mm,
            "opening_end_padding_mm": self.opening_end_padding_mm,
            "pin1_marker": self.pin1_marker,
            "shape": self.shape,
            "output_layer": self.output_layer,
            "style": {
                "typography": {
                    "font_name": typography.font_name,
                    "height_mm": typography.height_mm,
                    "width_mm": typography.width_mm,
                    "line_spacing": typography.line_spacing,
                    "alignment": typography.alignment,
                },
                "shape": {
                    "padding": {
                        "top": shape_style.padding.top,
                        "right": shape_style.padding.right,
                        "bottom": shape_style.padding.bottom,
                        "left": shape_style.padding.left,
                    },
                    "border_thickness_mm": shape_style.border_thickness_mm,
                    "corner_radius_mm": shape_style.corner_radius_mm,
                    "feature_size_mm": shape_style.feature_size_mm,
                    "filled": shape_style.filled,
                    "inverted": shape_style.inverted,
                    "direction": shape_style.direction,
                    "start_cap": shape_style.start_cap,
                    "end_cap": shape_style.end_cap,
                },
            },
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "PinHeaderSpec":
        style_data = data.get("style", {})
        typography_data = style_data.get("typography", {})
        shape_data = style_data.get("shape", {})
        padding_data = shape_data.get("padding", {})
        style = DocumentStyle(
            typography=TypographyStyle(
                font_name=str(typography_data.get("font_name", "UbuntuMono-B")),
                height_mm=float(typography_data.get("height_mm", 1.0)),
                width_mm=float(typography_data.get("width_mm", 0.0)),
                line_spacing=float(typography_data.get("line_spacing", 1.5)),
                alignment=str(typography_data.get("alignment", "center")).lower(),
            ),
            shape=ShapeStyle(
                padding=Padding(
                    top=float(padding_data.get("top", 0.3)),
                    right=float(padding_data.get("right", 0.3)),
                    bottom=float(padding_data.get("bottom", 0.3)),
                    left=float(padding_data.get("left", 0.3)),
                ),
                border_thickness_mm=float(shape_data.get("border_thickness_mm", 0.2)),
                corner_radius_mm=float(shape_data.get("corner_radius_mm", 0.5)),
                feature_size_mm=float(shape_data.get("feature_size_mm", 0.75)),
                filled=bool(shape_data.get("filled", False)),
                inverted=bool(shape_data.get("inverted", False)),
                direction=str(shape_data.get("direction", "right")),
                start_cap=str(shape_data.get("start_cap", "square")),
                end_cap=str(shape_data.get("end_cap", "rounded")),
            ),
        )
        return cls(
            pin_count=int(data.get("pin_count", 0)),
            pin_labels=tuple(str(value) for value in data.get("pin_labels", ())),
            pitch_mm=float(data.get("pitch_mm", 2.54)),
            orientation=str(data.get("orientation", "horizontal")),
            pin1_end=str(data.get("pin1_end", "start")),
            label_side=str(data.get("label_side", "above")),
            pad_clearance_mm=float(data.get("pad_clearance_mm", 2.0)),
            leading_padding_mm=float(data.get("leading_padding_mm", 1.27)),
            trailing_padding_mm=float(data.get("trailing_padding_mm", 1.27)),
            label_padding_mm=float(data.get("label_padding_mm", 0.3)),
            pin_outer_padding_mm=(
                float(data["pin_outer_padding_mm"])
                if data.get("pin_outer_padding_mm") is not None
                else None
            ),
            pin_to_label_gap_mm=(
                float(data["pin_to_label_gap_mm"])
                if data.get("pin_to_label_gap_mm") is not None
                else None
            ),
            label_outer_padding_mm=(
                float(data["label_outer_padding_mm"])
                if data.get("label_outer_padding_mm") is not None
                else None
            ),
            rail_cross_size_mm=float(data.get("rail_cross_size_mm", 0.0)),
            # Existing 0.3.0-dev headers always used a continuous opening.
            opening_mode=str(data.get("opening_mode", "continuous")),
            opening_shape=str(data.get("opening_shape", "pill")),
            individual_opening_shape=str(data.get("individual_opening_shape", "pill")),
            opening_corner_radius_mm=float(data.get("opening_corner_radius_mm", 0.5)),
            opening_end_padding_mm=float(data.get("opening_end_padding_mm", 0.0)),
            pin1_marker=bool(data.get("pin1_marker", True)),
            shape=str(data.get("shape", "rounded_rectangle")),
            output_layer=str(data.get("output_layer", FRONT_SILKSCREEN)),
            style=style,
            schema_version=int(data.get("schema_version", 0)),
            generator_version=str(data.get("generator_version", "unknown")),
        )

    @classmethod
    def from_json(cls, value: str) -> "PinHeaderSpec":
        data = json.loads(value)
        if not isinstance(data, Mapping):
            raise ValueError("Pin-header JSON must contain an object")
        return cls.from_dict(data)


@dataclass(frozen=True)
class HeaderLayout:
    spec: PinHeaderSpec
    pin_centres: Tuple[Point, ...]
    label_centres: Tuple[Point, ...]
    label_sizes: Tuple[Size, ...]
    label_rotations_deg: Tuple[float, ...]
    rail: ShapeGeometry
    rail_style: ShapeStyle
    rail_rotation_deg: float
    connector_keepout: Polygon
    pad_guides: Tuple[Polygon, ...]
    pin1_marker: Optional[Polygon]
    bounds_min: Point
    bounds_max: Point
    anchor: Point = Point()

    @property
    def size(self) -> Size:
        return Size(self.bounds_max.x - self.bounds_min.x, self.bounds_max.y - self.bounds_min.y)

    def to_composition_document(self) -> CompositionDocument:
        text_objects = tuple(
            TextObject(
                "header.label.{}".format(index + 1),
                label,
                position=centre,
                rotation_deg=rotation,
            )
            for index, (label, centre, rotation) in enumerate(
                zip(self.spec.pin_labels, self.label_centres, self.label_rotations_deg)
            )
        )
        guide_objects = tuple(
            GuideObject(
                "header.pad-guide.{}".format(index + 1),
                guide_type="circle",
                position=centre,
                size=Size(self.spec.pad_clearance_mm, self.spec.pad_clearance_mm),
            )
            for index, centre in enumerate(self.pin_centres)
        )
        keepout_min, keepout_max = polygon_bounds((self.connector_keepout,))
        keepout_guide = GuideObject(
            "header.connector-keepout",
            guide_type="connector_keepout",
            position=Point(
                (keepout_min.x + keepout_max.x) / 2.0,
                (keepout_min.y + keepout_max.y) / 2.0,
            ),
            size=Size(keepout_max.x - keepout_min.x, keepout_max.y - keepout_min.y),
        )
        marker_objects = ()
        if self.pin1_marker:
            marker_min, marker_max = polygon_bounds((self.pin1_marker,))
            marker_objects = (
                IconObject(
                    "header.pin1-marker",
                    asset_id="builtin.pin1-triangle",
                    position=Point((marker_min.x + marker_max.x) / 2.0, (marker_min.y + marker_max.y) / 2.0),
                    size=Size(marker_max.x - marker_min.x, marker_max.y - marker_min.y),
                ),
            )
        rail = ShapeObject(
            "header.rail",
            shape=self.spec.shape,
            position=self.rail.content_box.centre,
            size=self.rail.outer_size,
            rotation_deg=self.rail_rotation_deg,
            content_ids=tuple(item.object_id for item in text_objects),
        )
        # The rendered rail centre is recovered from its bounds because the
        # content-box centre describes padding, not object placement.
        rail_min, rail_max = polygon_bounds((self.rail.regions[0].outer,))
        rail = ShapeObject(
            rail.object_id,
            shape=rail.shape,
            position=Point((rail_min.x + rail_max.x) / 2.0, (rail_min.y + rail_max.y) / 2.0),
            size=rail.size,
            rotation_deg=rail.rotation_deg,
            content_ids=rail.content_ids,
        )
        children = (rail.object_id,) + tuple(
            item.object_id for item in text_objects + marker_objects + (keepout_guide,) + guide_objects
        )
        group = GroupObject("header.group", children)
        return CompositionDocument(
            objects=text_objects + (rail,) + marker_objects + (keepout_guide,) + guide_objects + (group,),
            output_layer=self.spec.output_layer,
            anchor=self.anchor,
            origin=Point(),
            size=self.size,
            style=replace(self.spec.style, shape=self.rail_style),
            generator_version=self.spec.generator_version,
        )


def _circle(centre: Point, diameter: float, segments: int = 32) -> Polygon:
    radius = diameter / 2.0
    return tuple(
        Point(
            centre.x + radius * math.cos(2.0 * math.pi * index / segments),
            centre.y + radius * math.sin(2.0 * math.pi * index / segments),
        )
        for index in range(segments)
    )


def _inside(point: Point, polygon: Polygon) -> bool:
    inside = False
    for index, start in enumerate(polygon):
        end = polygon[(index + 1) % len(polygon)]
        if (start.y > point.y) != (end.y > point.y):
            crossing = start.x + (point.y - start.y) * (end.x - start.x) / (end.y - start.y)
            if crossing > point.x:
                inside = not inside
    return inside


def _pin1_marker(
    spec: PinHeaderSpec,
    pin1: Point,
    label: Point,
    label_size: Size,
    outline: Polygon,
    cross_size: float,
) -> Polygon:
    """Place the pin-1 triangle on the label edge without touching the label.

    The enclosure size is a user-controlled dimension, so the marker adapts to
    the free space: beside the label when it fits, otherwise next to it at the
    pin-1 end, otherwise smaller.
    """
    horizontal = spec.orientation == "horizontal"
    outward = -1.0 if spec.label_side in ("above", "left") else 1.0
    towards_end = -1.0 if spec.pin1_end == "start" else 1.0
    low, high = polygon_bounds((outline,))
    if horizontal:
        edge = low.y if outward < 0 else high.y
        end = low.x if towards_end < 0 else high.x
        row, label_cross = pin1.x, label.y
    else:
        edge = low.x if outward < 0 else high.x
        end = low.y if towards_end < 0 else high.y
        row, label_cross = pin1.y, label.x

    size = min(0.4, cross_size * 0.2)
    if size <= 0.05:
        size = min(0.2, cross_size * 0.1)

    def triangle(axis: float, extent: float) -> Polygon:
        tip = edge - outward * extent * 0.15
        base = edge - outward * extent
        points = ((axis, tip), (axis - extent / 2.0, base), (axis + extent / 2.0, base))
        return tuple(Point(a, c) if horizontal else Point(c, a) for a, c in points)

    free = abs(edge - label_cross) - label_size.width / 2.0
    if size + PIN1_MARKER_CLEARANCE_MM <= free:
        return triangle(row, size)
    for extent in (size, size * 0.75):
        offset = label_size.height / 2.0 + PIN1_MARKER_CLEARANCE_MM + extent / 2.0
        candidate = triangle(row + towards_end * offset, extent)
        if (offset + extent / 2.0 <= abs(end - row)
                and all(_inside(point, outline) for point in candidate)):
            return candidate
    # Nothing larger fits a tight or strongly rounded enclosure.
    return triangle(row, min(size, max(0.15, free - PIN1_MARKER_CLEARANCE_MM)))


def layout_pin_header(spec: PinHeaderSpec, label_sizes: Sequence[Size]) -> HeaderLayout:
    """Lay out one enclosure around a pin row and its aligned labels.

    Across the short axis the layout is always::

        outer padding | connector clearance | label gap | label | outer padding

    ``label_side`` selects which side of the pins contains the labels.  Labels
    align at the edge furthest from the pins, so a vertical row with pins on
    the left has right-aligned text.  Horizontal rows use the same layout
    rotated 90 degrees.
    """
    sizes = tuple(label_sizes)
    if len(sizes) != spec.pin_count:
        raise ValueError("label size count must match pin_count")
    maximum_height = maximum_pin_label_height(spec.pitch_mm)
    oversized = max((size.height for size in sizes), default=0.0)
    if oversized > maximum_height + 1e-9:
        raise ValueError(
            "Rendered text height {:.2f} mm is too large for {:.2f} mm pin spacing; "
            "maximum is {:.2f} mm".format(
                oversized, spec.pitch_mm, maximum_height
            )
        )

    direction = 1.0 if spec.pin1_end == "start" else -1.0
    if spec.orientation == "horizontal":
        pin_centres = tuple(Point(direction * index * spec.pitch_mm, 0.0) for index in range(spec.pin_count))
        axis_values = tuple(point.x for point in pin_centres)
        rotations = tuple(-90.0 if spec.label_side == "above" else 90.0 for _ in sizes)
        # Rotated text is one capital-height wide along the pin row and its
        # natural text width extends away from the connector.
        label_axis_sizes = tuple(size.height for size in sizes)
        label_cross_sizes = tuple(size.width for size in sizes)
    else:
        pin_centres = tuple(Point(0.0, direction * index * spec.pitch_mm) for index in range(spec.pin_count))
        axis_values = tuple(point.y for point in pin_centres)
        label_axis_sizes = tuple(size.height for size in sizes)
        label_cross_sizes = tuple(size.width for size in sizes)
        rotations = tuple(0.0 for _ in sizes)

    clearance_radius = spec.pad_clearance_mm / 2.0
    first_axis = axis_values[0]
    last_axis = axis_values[-1]
    if direction > 0:
        axis_min = first_axis - clearance_radius - spec.leading_padding_mm
        axis_max = last_axis + clearance_radius + spec.trailing_padding_mm
    else:
        axis_min = last_axis - clearance_radius - spec.trailing_padding_mm
        axis_max = first_axis + clearance_radius + spec.leading_padding_mm
    if spec.opening_mode == "continuous":
        minimum_end_padding = (
            spec.leading_padding_mm if direction > 0 else spec.trailing_padding_mm
        )
        maximum_end_padding = (
            spec.trailing_padding_mm if direction > 0 else spec.leading_padding_mm
        )
        axis_min = min(
            axis_min,
            min(axis_values)
            - clearance_radius
            - spec.opening_end_padding_mm
            - minimum_end_padding,
        )
        axis_max = max(
            axis_max,
            max(axis_values)
            + clearance_radius
            + spec.opening_end_padding_mm
            + maximum_end_padding,
        )
    for centre, label_axis_size in zip(axis_values, label_axis_sizes):
        axis_min = min(axis_min, centre - label_axis_size / 2.0 - spec.label_padding_mm)
        axis_max = max(axis_max, centre + label_axis_size / 2.0 + spec.label_padding_mm)

    # The old one-value label padding remains the fallback for a saved 0.4
    # header.  New headers can independently control the clearance outside
    # the pins, the pin-to-text gap, and the outside edge after the labels.
    pin_outer_padding = (
        spec.label_padding_mm
        if spec.pin_outer_padding_mm is None
        else spec.pin_outer_padding_mm
    )
    pin_to_label_gap = (
        spec.label_padding_mm
        if spec.pin_to_label_gap_mm is None
        else spec.pin_to_label_gap_mm
    )
    label_outer_padding = (
        spec.label_padding_mm
        if spec.label_outer_padding_mm is None
        else spec.label_outer_padding_mm
    )
    maximum_label_cross = max(label_cross_sizes, default=0.0)
    negative_side = spec.label_side in ("above", "left")
    near_edge = (
        -clearance_radius - pin_to_label_gap
        if negative_side
        else clearance_radius + pin_to_label_gap
    )
    far_text_edge = near_edge - maximum_label_cross if negative_side else near_edge + maximum_label_cross
    cross_min = (
        far_text_edge - label_outer_padding
        if negative_side
        else -clearance_radius - pin_outer_padding
    )
    cross_max = (
        clearance_radius + pin_outer_padding
        if negative_side
        else far_text_edge + label_outer_padding
    )
    # An outline is drawn inside the enclosure edge. Reserve its full width so
    # a thicker border grows outward instead of covering labels and openings.
    border = 0.0 if spec.style.shape.filled else spec.style.shape.border_thickness_mm
    axis_min -= border
    axis_max += border
    cross_min -= border
    cross_max += border
    # A fixed cross-axis rail dimension makes a predictable block around a
    # connector.  The free room is intentionally placed between connector and
    # text so the labels remain aligned at the outer edge (right-aligned for
    # a vertical row with pins on the left).
    natural_cross_size = cross_max - cross_min
    if spec.rail_cross_size_mm > natural_cross_size:
        if negative_side:
            cross_min = cross_max - spec.rail_cross_size_mm
            far_text_edge = cross_min + border + label_outer_padding
        else:
            cross_max = cross_min + spec.rail_cross_size_mm
            far_text_edge = cross_max - border - label_outer_padding
    cross_size = max(0.001, cross_max - cross_min)
    axis_centre = (axis_min + axis_max) / 2.0
    axis_size = max(0.001, axis_max - axis_min)
    cross_centre = (cross_min + cross_max) / 2.0

    # The header has a shared label lane, so left/centre/right alignment is
    # meaningful even when individual labels have different widths.  Earlier
    # builds always forced labels to the outer edge, leaving the UI alignment
    # control disabled despite there being useful space to align within.
    label_lane_min = min(near_edge, far_text_edge)
    label_lane_max = max(near_edge, far_text_edge)
    alignment = spec.style.typography.alignment

    def label_cross_centre(label_size: float) -> float:
        if spec.orientation == "horizontal":
            # Header text is rotated by ±90°. Keep the familiar local text
            # meaning of left/right after that rotation: right alignment lands
            # on the rail's outside edge whether labels are above or below.
            if alignment == "left":
                return (
                    near_edge - label_size / 2.0
                    if negative_side
                    else near_edge + label_size / 2.0
                )
            if alignment == "right":
                return (
                    far_text_edge + label_size / 2.0
                    if negative_side
                    else far_text_edge - label_size / 2.0
                )
            return (label_lane_min + label_lane_max) / 2.0
        if alignment == "left":
            return label_lane_min + label_size / 2.0
        if alignment == "right":
            return label_lane_max - label_size / 2.0
        return (label_lane_min + label_lane_max) / 2.0

    label_cross_centres = tuple(
        label_cross_centre(label_size)
        for label_size in label_cross_sizes
    )
    if spec.orientation == "horizontal":
        rail_centre = Point(axis_centre, cross_centre)
        rail_rotation = 0.0
        label_centres = tuple(
            Point(point.x, cross) for point, cross in zip(pin_centres, label_cross_centres)
        )
    else:
        rail_centre = Point(cross_centre, axis_centre)
        rail_rotation = 90.0
        label_centres = tuple(
            Point(cross, point.y) for point, cross in zip(pin_centres, label_cross_centres)
        )

    # Shapes are authored along the pin axis, then vertical headers rotate the
    # same geometry 90 degrees.  For the asymmetric header shape, style names
    # are semantic: start_cap is the pin-side long edge and end_cap is the
    # label-side long edge.  Map those onto the local top/bottom corners.
    rail_size = Size(axis_size, cross_size)
    rail_object = ShapeObject("header.rail", shape=spec.shape, size=rail_size)
    # All required spacing is already included in ``rail_size``.  Do not let
    # the generic label padding expand the explicitly dimensioned enclosure a
    # second time.
    rail_style = replace(spec.style.shape, padding=Padding())
    if spec.shape == "custom_long_edges":
        pin_edge = rail_style.start_cap
        label_edge = rail_style.end_cap
        pin_is_local_top = (
            not negative_side if spec.orientation == "horizontal" else negative_side
        )
        rail_style = replace(
            rail_style,
            start_cap=pin_edge if pin_is_local_top else label_edge,
            end_cap=label_edge if pin_is_local_top else pin_edge,
        )
    rail = render_shape(rail_object, rail_style)
    # Layout geometry stays in board coordinates. Mirroring happens once at
    # preview/export boundaries, just like ordinary Kobee Studio labels.
    rail = transform_geometry(
        rail,
        FRONT_SILKSCREEN,
        rotation_deg=rail_rotation,
        translation=rail_centre,
    )
    rail_min, rail_max = polygon_bounds((rail.regions[0].outer,))
    guides = tuple(_circle(centre, spec.pad_clearance_mm) for centre in pin_centres)
    keepout_axis_min = min(axis_values) - clearance_radius - spec.opening_end_padding_mm
    keepout_axis_max = max(axis_values) + clearance_radius + spec.opening_end_padding_mm
    keepout_axis_size = keepout_axis_max - keepout_axis_min
    keepout_axis_centre = (keepout_axis_min + keepout_axis_max) / 2.0
    if spec.orientation == "horizontal":
        keepout_size = Size(keepout_axis_size, spec.pad_clearance_mm)
        keepout_centre = Point(keepout_axis_centre, 0.0)
    else:
        keepout_size = Size(spec.pad_clearance_mm, keepout_axis_size)
        keepout_centre = Point(0.0, keepout_axis_centre)
    keepout_object = ShapeObject(
        "header.connector-keepout", shape=spec.opening_shape, size=keepout_size
    )
    keepout_style = replace(
        spec.style.shape,
        padding=Padding(),
        corner_radius_mm=spec.opening_corner_radius_mm,
        filled=True,
        inverted=False,
        border_thickness_mm=0.0,
    )
    if spec.opening_mode == "individual" and spec.individual_opening_shape != "pill":
        contour = shape_contour(
            spec.individual_opening_shape,
            Size(spec.pad_clearance_mm, spec.pad_clearance_mm),
            keepout_style,
        )
        guides = tuple(
            tuple(Point(centre.x + point.x, centre.y + point.y) for point in contour)
            for centre in pin_centres
        )
    keepout_geometry = render_shape(keepout_object, keepout_style)
    keepout_geometry = transform_geometry(
        keepout_geometry,
        FRONT_SILKSCREEN,
        translation=keepout_centre,
    )
    connector_keepout = keepout_geometry.regions[0].outer
    # The marker sits inside the border, not underneath it.
    marker_outline = inset_polygon(rail.regions[0].outer, border) or rail.regions[0].outer
    marker = _pin1_marker(
        spec, pin_centres[0], label_centres[0], sizes[0], marker_outline, cross_size - 2.0 * border
    ) if spec.pin1_marker else None

    return HeaderLayout(
        spec=spec,
        pin_centres=pin_centres,
        label_centres=label_centres,
        label_sizes=sizes,
        label_rotations_deg=rotations,
        rail=rail,
        rail_style=rail_style,
        rail_rotation_deg=rail_rotation,
        connector_keepout=connector_keepout,
        pad_guides=guides,
        pin1_marker=marker,
        bounds_min=rail_min,
        bounds_max=rail_max,
    )


def mirror_layout_for_output(layout: HeaderLayout) -> HeaderLayout:
    """Return the front-view bottom-layer mirror, or the unchanged layout."""
    if not is_bottom(layout.spec.output_layer):
        return layout

    def mirror_point(point: Point) -> Point:
        return Point(-point.x, point.y)

    def mirror_polygon(polygon: Polygon) -> Polygon:
        return tuple(mirror_point(point) for point in reversed(polygon))

    rail = ShapeGeometry(
        regions=tuple(
            type(region)(
                outer=mirror_polygon(region.outer),
                holes=tuple(mirror_polygon(hole) for hole in region.holes),
            )
            for region in layout.rail.regions
        ),
        outer_size=layout.rail.outer_size,
        content_box=type(layout.rail.content_box)(
            size=layout.rail.content_box.size,
            centre=mirror_point(layout.rail.content_box.centre),
        ),
        content_polarity=layout.rail.content_polarity,
    )
    return HeaderLayout(
        spec=layout.spec,
        pin_centres=tuple(mirror_point(point) for point in layout.pin_centres),
        label_centres=tuple(mirror_point(point) for point in layout.label_centres),
        label_sizes=layout.label_sizes,
        label_rotations_deg=tuple(-rotation for rotation in layout.label_rotations_deg),
        rail=rail,
        rail_style=layout.rail_style,
        rail_rotation_deg=-layout.rail_rotation_deg,
        connector_keepout=mirror_polygon(layout.connector_keepout),
        pad_guides=tuple(mirror_polygon(polygon) for polygon in layout.pad_guides),
        pin1_marker=mirror_polygon(layout.pin1_marker) if layout.pin1_marker else None,
        bounds_min=Point(-layout.bounds_max.x, layout.bounds_min.y),
        bounds_max=Point(-layout.bounds_min.x, layout.bounds_max.y),
        anchor=mirror_point(layout.anchor),
    )
