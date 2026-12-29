"""Resolve overlapping glyph contours into clean, non-crossing outlines.

Fonts are filled with the nonzero winding rule, so variable fonts freely draw
one letter from overlapping strokes. The polygon pipeline treats nested
contours as even-odd holes, which punches gaps where strokes overlap. This
module keeps only the edges that separate ink from no ink.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple


XY = Tuple[float, float]
_Node = Tuple[int, int]

# Fine enough to be invisible at PCB scale, coarse enough to merge the
# rounding noise of independently computed intersections.
GRID = 20000
_SLABS = 64


def _ring(contour: Sequence[XY]) -> List[_Node]:
    points: List[_Node] = []
    for x, y in contour:
        node = (round(x * GRID), round(y * GRID))
        if not points or node != points[-1]:
            points.append(node)
    while len(points) > 1 and points[0] == points[-1]:
        points.pop()
    return points


def _split_points(a: _Node, b: _Node, c: _Node, d: _Node) -> Tuple[List[_Node], List[_Node]]:
    """Return points that must split segment ab and segment cd."""
    rx, ry = b[0] - a[0], b[1] - a[1]
    sx, sy = d[0] - c[0], d[1] - c[1]
    qx, qy = c[0] - a[0], c[1] - a[1]
    cross = rx * sy - ry * sx
    if cross == 0:
        if qx * ry - qy * rx != 0:
            return [], []

        def inside(p, start, end):
            dot = (p[0] - start[0]) * (end[0] - start[0]) + (p[1] - start[1]) * (end[1] - start[1])
            return 0 < dot < (end[0] - start[0]) ** 2 + (end[1] - start[1]) ** 2

        return [p for p in (c, d) if inside(p, a, b)], [p for p in (a, b) if inside(p, c, d)]
    t = (qx * sy - qy * sx) / cross
    u = (qx * ry - qy * rx) / cross
    if not (-1e-9 <= t <= 1 + 1e-9 and -1e-9 <= u <= 1 + 1e-9):
        return [], []
    point = (round(a[0] + t * rx), round(a[1] + t * ry))
    return (
        [point] if point not in (a, b) else [],
        [point] if point not in (c, d) else [],
    )


def _planar_edges(rings: Sequence[Sequence[_Node]]) -> Tuple[Dict[Tuple[_Node, _Node], int], bool]:
    """Split every edge at crossings; return net winding per edge and whether any crossed."""
    edges = [
        (ring[i], ring[(i + 1) % len(ring)])
        for ring in rings for i in range(len(ring))
    ]
    order = sorted(range(len(edges)), key=lambda i: min(edges[i][0][0], edges[i][1][0]))
    cuts: List[List[_Node]] = [[] for _ in edges]
    active: List[int] = []
    for index in order:
        a, b = edges[index]
        left, right = min(a[0], b[0]), max(a[0], b[0])
        low, high = min(a[1], b[1]), max(a[1], b[1])
        still = []
        for other in active:
            c, d = edges[other]
            if max(c[0], d[0]) < left:
                continue
            still.append(other)
            if max(c[1], d[1]) < low or min(c[1], d[1]) > high:
                continue
            first, second = _split_points(a, b, c, d)
            cuts[index].extend(first)
            cuts[other].extend(second)
        still.append(index)
        active = still
    net: Dict[Tuple[_Node, _Node], int] = {}
    seen = set()
    crossed = any(cuts)
    for (a, b), points in zip(edges, cuts):
        chain = [a] + sorted(
            set(points), key=lambda p: (p[0] - a[0]) ** 2 + (p[1] - a[1]) ** 2
        ) + [b]
        for start, end in zip(chain, chain[1:]):
            if start == end:
                continue
            key, sign = ((start, end), 1) if start < end else ((end, start), -1)
            crossed = crossed or key in seen
            seen.add(key)
            net[key] = net.get(key, 0) + sign
    return {key: value for key, value in net.items() if value}, crossed


def _boundary(net: Dict[Tuple[_Node, _Node], int]) -> List[Tuple[_Node, _Node]]:
    """Keep edges with ink on exactly one side, directed with ink on the left."""
    if not net:
        return []
    bottom = min(min(a[1], b[1]) for a, b in net)
    top = max(max(a[1], b[1]) for a, b in net)
    height = max(1.0, (top - bottom) / _SLABS)

    def slab(y: float) -> int:
        return max(0, min(_SLABS - 1, int((y - bottom) / height)))

    slabs: List[list] = [[] for _ in range(_SLABS)]
    for (a, b), winding in net.items():
        if a[1] == b[1]:
            continue
        low, high, sign = (a, b, winding) if a[1] < b[1] else (b, a, -winding)
        for index in range(slab(low[1]), slab(high[1]) + 1):
            slabs[index].append((low, high, sign))

    def winding_at(x: float, y: float) -> int:
        total = 0
        for low, high, sign in slabs[slab(y)]:
            if low[1] <= y < high[1]:
                if low[0] + (y - low[1]) * (high[0] - low[0]) / (high[1] - low[1]) > x:
                    total += sign
        return total

    result = []
    for (a, b) in net:
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        # Irrational-looking offsets avoid sampling exactly on a vertex row.
        x = a[0] + dx * 0.4871 - dy / length * 1.37
        y = a[1] + dy * 0.4871 + dx / length * 1.37
        left = winding_at(x, y) != 0
        x = a[0] + dx * 0.4871 + dy / length * 1.37
        y = a[1] + dy * 0.4871 - dx / length * 1.37
        right = winding_at(x, y) != 0
        if left != right:
            result.append((a, b) if left else (b, a))
    return result


def _stitch(edges: Sequence[Tuple[_Node, _Node]]) -> Optional[List[List[_Node]]]:
    outgoing: Dict[_Node, List[_Node]] = {}
    balance: Dict[_Node, int] = {}
    for start, end in edges:
        outgoing.setdefault(start, []).append(end)
        balance[start] = balance.get(start, 0) + 1
        balance[end] = balance.get(end, 0) - 1
    if any(balance.values()):
        return None
    loops = []
    for origin in list(outgoing):
        while outgoing[origin]:
            loop = [origin]
            previous, current = None, origin
            while True:
                choices = outgoing[current]
                if previous is None or len(choices) == 1:
                    following = choices.pop()
                else:
                    # Take the sharpest left turn so rings that merely touch
                    # at one point stay separate simple loops.
                    heading = math.atan2(current[1] - previous[1], current[0] - previous[0])
                    following = max(choices, key=lambda p: math.remainder(
                        math.atan2(p[1] - current[1], p[0] - current[0]) - heading, math.tau))
                    choices.remove(following)
                previous, current = current, following
                if current == origin:
                    break
                loop.append(current)
            if len(loop) >= 3:
                loops.append(loop)
    return loops


def _simplify(loop: List[_Node]) -> List[_Node]:
    """Drop points left on straight edges by splitting."""
    kept = [
        point for i, point in enumerate(loop)
        if (point[0] - loop[i - 1][0]) * (loop[(i + 1) % len(loop)][1] - point[1])
        != (point[1] - loop[i - 1][1]) * (loop[(i + 1) % len(loop)][0] - point[0])
    ]
    return kept if len(kept) >= 3 else []


def resolve_overlaps(contours: Sequence[Sequence[XY]], force: bool = False) -> Optional[List[List[XY]]]:
    """Return nonzero-union contours, or None when the originals are already clean.

    None is also returned if the result cannot be stitched reliably, so the
    caller always has the unmodified outline to fall back on.
    """
    rings = [ring for ring in map(_ring, contours) if len(ring) >= 3]
    if not rings:
        return None
    net, crossed = _planar_edges(rings)
    if not crossed and not force:
        return None
    loops = _stitch(_boundary(net))
    if not loops:
        return None
    return [
        [(x / GRID, y / GRID) for x, y in ring]
        for ring in map(_simplify, loops) if ring
    ]


def _bounds(contours: Sequence[Sequence[XY]]):
    xs = [x for contour in contours for x, _ in contour]
    ys = [y for contour in contours for _, y in contour]
    return min(xs), min(ys), max(xs), max(ys)


def resolve_text_outlines(glyphs: Sequence[Sequence[Sequence[XY]]]) -> List[List[List[XY]]]:
    """Clean each glyph, then merge neighbours that touch, such as script joins."""
    clean = []
    for contours in glyphs:
        contours = [list(contour) for contour in contours if len(contour) >= 3]
        if contours:
            clean.append(resolve_overlaps(contours) or contours)
    groups: List[Tuple[tuple, list]] = []
    for contours in clean:
        box = _bounds(contours)
        members = [contours]
        apart = []
        for other_box, other in groups:
            if (other_box[0] <= box[2] and box[0] <= other_box[2]
                    and other_box[1] <= box[3] and box[1] <= other_box[3]):
                members = other + members
                box = (min(box[0], other_box[0]), min(box[1], other_box[1]),
                       max(box[2], other_box[2]), max(box[3], other_box[3]))
            else:
                apart.append((other_box, other))
        groups = apart + [(box, members)]
    result = []
    for _, members in groups:
        if len(members) > 1:
            flat = [contour for contours in members for contour in contours]
            if _planar_edges([ring for ring in map(_ring, flat) if len(ring) >= 3])[1]:
                # Shared orientation first: a counter-wound neighbour would
                # otherwise cancel the ink it overlaps.
                oriented = [
                    contour for contours in members
                    for contour in (resolve_overlaps(contours, force=True) or contours)
                ]
                merged = resolve_overlaps(oriented)
                if merged:
                    result.append(merged)
                    continue
        result.extend(members)
    return result
