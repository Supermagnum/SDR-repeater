#!/usr/bin/env python3
"""layout-v1: rip non-stitch copper, swap SH2/SH3 blocks, orient PAs toward SH1.

Rules: no schematic edits; locked SH/J/FB/mounting untouched; footprints move/rotate only.
Does not route.
"""
from __future__ import annotations

import math
import re
import shutil
import uuid
from pathlib import Path

PCB = Path(__file__).resolve().parents[1] / "sdr-repeater.kicad_pcb"
BACKUP = Path(__file__).resolve().parents[1] / "sdr-repeater.kicad_pcb.bak-pre-reassign"

CANS = {
    "SH1": (141.07, 51.92),
    "SH2": (94.32, 51.92),
    "SH3": (95.07, 104.68),
    "SH4": (141.20, 104.68),
}
CAN_HALF = 44.37 / 2.0
BOARD = (27.4, 28.2, 187.4, 128.2)

LOCKED_REFS = {
    "SH1",
    "SH2",
    "SH3",
    "SH4",
    "J1",
    "J2",
    "J3",
    "FB4",
    "FB5",
    "FB6",
    "FB7",
    "FB8",
    "FB9",
    "H1",
    "H2",
    "H3",
    "H4",
}

# RFIC + driver + IN_sel currently in SH2 → move to SH3
RFIC_REFS = {
    "U12",
    "Y1",
    "U10",
    "U11",
    "U4",
    "U5",
    "L14",
    "L15",
    "L16",
    "C35",
    "C36",
    "C45",
    "C46",
    "C53",
    "C54",
    "C55",
    "C56",
    "C57",
    *{f"R{i}" for i in range(24, 37)},
}

# UHF PA currently in SH3 → move to SH2
UHF_REFS = {
    "U1",
    "TH1",
    "C58",
    "L1",
    "L2",
    "L3",
    "L4",
    "Q1",
    "Q2",
    "Q3",
    *{f"C{i}" for i in range(1, 15)},
    *{f"R{i}" for i in range(1, 6)},
}

# VHF PA stays in SH4; rotated so RF out faces SH1 (north)
VHF_REFS = {
    "U2",
    "TH2",
    "C60",
    "L5",
    "L6",
    "L7",
    "L8",
    "L9",
    "L10",
    "Q4",
    "Q5",
    "Q6",
    *{f"C{i}" for i in range(15, 28)},
    *{f"R{i}" for i in range(6, 11)},
}

# ADS1118 sense passives near U9 — do not move with RFIC can swap
TEMP_NEAR_U9 = {"R37", "R38", "R39", "R40", "C59", "C61"}


def footprint_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    i = 0
    while True:
        start = text.find('(footprint "', i)
        if start < 0:
            break
        depth = 0
        j = start
        while j < len(text):
            c = text[j]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    spans.append((start, j + 1))
                    break
            j += 1
        i = start + 1
    return spans


def top_level_blocks(text: str, keyword: str) -> list[tuple[int, int, str]]:
    """Return (start, end, body) for top-level (keyword ...) under the root pcb."""
    out: list[tuple[int, int, str]] = []
    # Board file is one root (kicad_pcb ...); scan children at indent \t(
    pat = re.compile(rf"\n\t\({re.escape(keyword)}\n")
    for m in pat.finditer(text):
        start = m.start() + 1  # at '('
        depth = 0
        j = start
        while j < len(text):
            c = text[j]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    out.append((start, j + 1, text[start : j + 1]))
                    break
            j += 1
    return out


def fmt_at(x: float, y: float, rot: float) -> str:
    rot = rot % 360.0
    if abs(rot) < 1e-9 or abs(rot - 360.0) < 1e-9:
        return f"(at {x:.4f} {y:.4f})"
    return f"(at {x:.4f} {y:.4f} {rot:.1f})"


def set_footprint_at(chunk: str, x: float, y: float, rot: float) -> str:
    new, n = re.subn(
        r"\(at [-\d.]+ [-\d.]+(?: [-\d.]+)?\)",
        fmt_at(x, y, rot),
        chunk,
        count=1,
    )
    if n != 1:
        raise RuntimeError("footprint at rewrite failed")
    return new


def parse_at(chunk: str) -> tuple[float, float, float]:
    m = re.search(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)", chunk)
    if not m:
        raise RuntimeError("no at in footprint")
    return float(m.group(1)), float(m.group(2)), float(m.group(3) or 0.0)


def ref_of(chunk: str) -> str | None:
    m = re.search(r'\(property "Reference" "([^"]+)"', chunk)
    return m.group(1) if m else None


def near_can_edge(x: float, y: float, tol: float = 1.5) -> bool:
    for cx, cy in CANS.values():
        dx, dy = abs(x - cx), abs(y - cy)
        if dx <= CAN_HALF + tol and dy <= CAN_HALF + tol:
            if abs(dx - CAN_HALF) <= tol and dy <= CAN_HALF + tol:
                return True
            if abs(dy - CAN_HALF) <= tol and dx <= CAN_HALF + tol:
                return True
    return False


def near_board_edge(x: float, y: float, tol: float = 4.0) -> bool:
    x0, y0, x1, y1 = BOARD
    return (
        abs(x - x0) <= tol
        or abs(x - x1) <= tol
        or abs(y - y0) <= tol
        or abs(y - y1) <= tol
    )


def kicad_rot_point(
    x: float, y: float, ox: float, oy: float, deg: float
) -> tuple[float, float]:
    """Rotate point around origin by footprint-style angle (KiCad Y-down)."""
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    rx, ry = x - ox, y - oy
    return ox + rx * c - ry * s, oy + rx * s + ry * c


def rip_tracks_and_vias(text: str) -> tuple[str, dict[str, int]]:
    """Remove segments/arcs/all vias except can/board-edge GND stitch.

    Thermal vias under U1/U2 are captured separately before rip and re-emitted
    after PA moves.
    """
    stats = {"segments": 0, "arcs": 0, "vias_ripped": 0, "vias_kept": 0}

    keep_via_spans: list[tuple[int, int]] = []
    rip_via_spans: list[tuple[int, int]] = []
    thermal_via_bodies: list[tuple[str, float, float]] = []  # (body, x, y) near U1/U2

    # Locate U1/U2 centres from current text
    u_pos: dict[str, tuple[float, float]] = {}
    for start, end in footprint_spans(text):
        chunk = text[start:end]
        ref = ref_of(chunk)
        if ref in ("U1", "U2"):
            x, y, _ = parse_at(chunk)
            u_pos[ref] = (x, y)

    for start, end, body in top_level_blocks(text, "via"):
        am = re.search(r"\(at ([-\d.]+) ([-\d.]+)\)", body)
        nm = re.search(r'\(net \d+ "([^"]*)"\)', body) or re.search(
            r'\(net "([^"]*)"\)', body
        )
        if not am:
            rip_via_spans.append((start, end))
            continue
        x, y = float(am.group(1)), float(am.group(2))
        net = nm.group(1) if nm else ""

        is_stitch = net == "GND" and (near_can_edge(x, y) or near_board_edge(x, y))
        is_thermal = False
        owner = None
        if net == "GND":
            for uref, (ux, uy) in u_pos.items():
                if abs(x - ux) <= 3.0 and abs(y - uy) <= 3.0 and not is_stitch:
                    is_thermal = True
                    owner = uref
                    break

        if is_stitch:
            keep_via_spans.append((start, end))
            stats["vias_kept"] += 1
        elif is_thermal and owner:
            thermal_via_bodies.append((body, x, y, owner))  # type: ignore
            rip_via_spans.append((start, end))  # remove old; re-add after move
            stats["vias_ripped"] += 1
        else:
            rip_via_spans.append((start, end))
            stats["vias_ripped"] += 1

    # Stash thermals on the function for later
    rip_tracks_and_vias.thermals = thermal_via_bodies  # type: ignore[attr-defined]

    seg_spans = [(s, e) for s, e, _ in top_level_blocks(text, "segment")]
    arc_spans = [(s, e) for s, e, _ in top_level_blocks(text, "arc")]
    stats["segments"] = len(seg_spans)
    stats["arcs"] = len(arc_spans)

    remove = sorted(seg_spans + arc_spans + rip_via_spans, key=lambda t: t[0], reverse=True)
    chars = list(text)
    # Safer: rebuild from ranges
    cut = sorted(remove)
    # merge overlapping (shouldn't)
    pieces: list[str] = []
    cursor = 0
    for s, e in cut:
        if s < cursor:
            continue
        pieces.append(text[cursor:s])
        # drop trailing newline if present before block
        if pieces[-1].endswith("\n") and text[s:e].startswith("("):
            pass
        cursor = e
        # skip one following newline
        if cursor < len(text) and text[cursor] == "\n":
            cursor += 1
    pieces.append(text[cursor:])
    return "".join(pieces), stats


def move_blocks(text: str) -> tuple[str, dict]:
    """Swap SH2/SH3 contents; reorient PAs toward SH1; move heatsinks."""
    info: dict = {"moved": [], "vhf_rot": 270.0}

    sh2, sh3, sh4 = CANS["SH2"], CANS["SH3"], CANS["SH4"]
    # Pure can-centre delta for RFIC SH2 → SH3
    d_rfic = (sh3[0] - sh2[0], sh3[1] - sh2[1])  # (+0.75, +52.76)

    # UHF SH3 → SH2, then shift east so RF out (+X) sits near shared wall with SH1
    d_uhf_base = (sh2[0] - sh3[0], sh2[1] - sh3[1])  # (-0.75, -52.76)
    uhf_east_shift = 8.0

    # Read current U1/U2
    spans = footprint_spans(text)
    by_ref: dict[str, tuple[int, int, str]] = {}
    for s, e in spans:
        chunk = text[s:e]
        ref = ref_of(chunk)
        if ref:
            by_ref[ref] = (s, e, chunk)

    u1 = parse_at(by_ref["U1"][2])
    u2 = parse_at(by_ref["U2"][2])

    # Target U2 near north wall of SH4, RF out faces north after +270°
    # After 270°, local +X → board -Y (toward SH1).
    u2_target = (sh4[0] - 2.0, sh4[1] - 8.0)  # near north, slightly west of centre
    vhf_rot_add = 270.0

    new_chunks: dict[str, str] = {}
    new_u1 = (
        u1[0] + d_uhf_base[0] + uhf_east_shift,
        u1[1] + d_uhf_base[1],
        u1[2],
    )
    # Transform VHF: rotate around old U2 by 270, then translate so U2 → target
    # First rotate U2 (stays at old centre under rotation), then translate
    u2_rot_pos = kicad_rot_point(u2[0], u2[1], u2[0], u2[1], vhf_rot_add)
    vhf_tx = u2_target[0] - u2_rot_pos[0]
    vhf_ty = u2_target[1] - u2_rot_pos[1]

    def place_ref(ref: str, x: float, y: float, rot: float) -> None:
        s, e, chunk = by_ref[ref]
        new_chunks[ref] = set_footprint_at(chunk, x, y, rot)
        info["moved"].append((ref, x, y, rot))

    for ref in sorted(RFIC_REFS):
        if ref not in by_ref:
            raise RuntimeError(f"missing RFIC ref {ref}")
        x, y, rot = parse_at(by_ref[ref][2])
        place_ref(ref, x + d_rfic[0], y + d_rfic[1], rot)

    for ref in sorted(UHF_REFS):
        if ref not in by_ref:
            raise RuntimeError(f"missing UHF ref {ref}")
        x, y, rot = parse_at(by_ref[ref][2])
        place_ref(
            ref,
            x + d_uhf_base[0] + uhf_east_shift,
            y + d_uhf_base[1],
            rot,
        )

    for ref in sorted(VHF_REFS):
        if ref not in by_ref:
            raise RuntimeError(f"missing VHF ref {ref}")
        x, y, rot = parse_at(by_ref[ref][2])
        nx, ny = kicad_rot_point(x, y, u2[0], u2[1], vhf_rot_add)
        place_ref(ref, nx + vhf_tx, ny + vhf_ty, (rot + vhf_rot_add) % 360.0)

    # Apply footprint replacements (reverse order)
    items = sorted(
        ((by_ref[ref][0], by_ref[ref][1], new_chunks[ref]) for ref in new_chunks),
        key=lambda t: t[0],
        reverse=True,
    )
    for s, e, chunk in items:
        text = text[:s] + chunk + text[e:]

    # Move B.Mask heatsink openings with PAs
    # Old U1 openings centred near (91.07, 103.68); old U2 near (137.2, 103.68)
    old_u1 = (u1[0], u1[1])
    old_u2 = (u2[0], u2[1])
    new_u1_xy = (new_u1[0], new_u1[1])
    new_u2_xy = u2_target

    def shift_rect(body: str, dx: float, dy: float) -> str:
        def repl_start(m: re.Match) -> str:
            return f"(start {float(m.group(1))+dx:.4f} {float(m.group(2))+dy:.4f})"

        def repl_end(m: re.Match) -> str:
            return f"(end {float(m.group(1))+dx:.4f} {float(m.group(2))+dy:.4f})"

        body = re.sub(r"\(start ([-\d.]+) ([-\d.]+)\)", repl_start, body, count=1)
        body = re.sub(r"\(end ([-\d.]+) ([-\d.]+)\)", repl_end, body, count=1)
        return body

    rects = top_level_blocks(text, "gr_rect")
    replacements: list[tuple[int, int, str]] = []
    for s, e, body in rects:
        if 'layer "B.Mask"' not in body:
            continue
        sm = re.search(r"\(start ([-\d.]+) ([-\d.]+)\)", body)
        em = re.search(r"\(end ([-\d.]+) ([-\d.]+)\)", body)
        if not sm or not em:
            continue
        cx = 0.5 * (float(sm.group(1)) + float(em.group(1)))
        cy = 0.5 * (float(sm.group(2)) + float(em.group(2)))
        if abs(cx - old_u1[0]) < 8 and abs(cy - old_u1[1]) < 8:
            dx, dy = new_u1_xy[0] - old_u1[0], new_u1_xy[1] - old_u1[1]
            replacements.append((s, e, shift_rect(body, dx, dy)))
            info.setdefault("heatsink", []).append(("U1", cx, cy, dx, dy))
        elif abs(cx - old_u2[0]) < 8 and abs(cy - old_u2[1]) < 8:
            # For VHF: rotate rect corners around old U2 then translate
            x0, y0 = float(sm.group(1)), float(sm.group(2))
            x1, y1 = float(em.group(1)), float(em.group(2))
            corners = [(x0, y0), (x1, y0), (x0, y1), (x1, y1)]
            rc = [
                kicad_rot_point(x, y, old_u2[0], old_u2[1], vhf_rot_add)
                for x, y in corners
            ]
            rc = [(x + vhf_tx, y + vhf_ty) for x, y in rc]
            xs = [p[0] for p in rc]
            ys = [p[1] for p in rc]
            new_body = re.sub(
                r"\(start [-\d.]+ [-\d.]+\)",
                f"(start {min(xs):.4f} {min(ys):.4f})",
                body,
                count=1,
            )
            new_body = re.sub(
                r"\(end [-\d.]+ [-\d.]+\)",
                f"(end {max(xs):.4f} {max(ys):.4f})",
                new_body,
                count=1,
            )
            replacements.append((s, e, new_body))
            info.setdefault("heatsink", []).append(("U2", cx, cy, vhf_tx, vhf_ty))

    for s, e, body in sorted(replacements, key=lambda t: t[0], reverse=True):
        text = text[:s] + body + text[e:]

    info["new_u1"] = new_u1_xy
    info["new_u2"] = new_u2_xy
    info["old_u1"] = old_u1
    info["old_u2"] = old_u2
    info["vhf_tx"] = (vhf_tx, vhf_ty)
    info["uhf_delta"] = (d_uhf_base[0] + uhf_east_shift, d_uhf_base[1])
    info["rfic_delta"] = d_rfic
    return text, info


def emit_moved_thermals(text: str, move_info: dict, thermals: list) -> tuple[str, int]:
    """Re-insert thermal GND vias relative to new U1/U2 positions."""
    if not thermals:
        return text, 0
    old_u1, old_u2 = move_info["old_u1"], move_info["old_u2"]
    new_u1, new_u2 = move_info["new_u1"], move_info["new_u2"]
    vhf_rot = move_info["vhf_rot"]
    vhf_tx, vhf_ty = move_info["vhf_tx"]

    bodies: list[str] = []
    for item in thermals:
        body, x, y, owner = item
        if owner == "U1":
            nx = x + (new_u1[0] - old_u1[0])
            ny = y + (new_u1[1] - old_u1[1])
        else:
            nx, ny = kicad_rot_point(x, y, old_u2[0], old_u2[1], vhf_rot)
            nx += vhf_tx
            ny += vhf_ty

        def repl_at(m: re.Match) -> str:
            return f"(at {nx:.4f} {ny:.4f})"

        new_body = re.sub(r"\(at [-\d.]+ [-\d.]+\)", repl_at, body, count=1)
        # fresh uuid to avoid duplicates
        new_body = re.sub(
            r'\(uuid "[^"]+"\)',
            f'(uuid "{uuid.uuid4()}")',
            new_body,
            count=1,
        )
        bodies.append(new_body)

    insert = "\n\t" + "\n\t".join(bodies) + "\n"
    # Insert before final closing paren of kicad_pcb
    idx = text.rstrip().rfind(")")
    text = text[:idx] + insert + text[idx:]
    return text, len(bodies)


def main() -> None:
    text = PCB.read_text()
    shutil.copy2(PCB, BACKUP)
    print(f"backup → {BACKUP}")

    text, rip_stats = rip_tracks_and_vias(text)
    thermals = getattr(rip_tracks_and_vias, "thermals", [])
    print("rip:", rip_stats, "thermals_to_move", len(thermals))

    text, move_info = move_blocks(text)
    print(
        f"moved {len(move_info['moved'])} footprints; "
        f"U1 {move_info['old_u1']} → {move_info['new_u1']}; "
        f"U2 {move_info['old_u2']} → {move_info['new_u2']}"
    )
    print("heatsink moves:", move_info.get("heatsink"))

    text, ntherm = emit_moved_thermals(text, move_info, thermals)
    print(f"reinserted thermal vias: {ntherm}")

    # Sanity: locked refs unchanged
    spans = footprint_spans(text)
    for s, e in spans:
        chunk = text[s:e]
        ref = ref_of(chunk)
        if ref in LOCKED_REFS:
            # just ensure still present
            parse_at(chunk)

    PCB.write_text(text)
    print(f"wrote {PCB}")


if __name__ == "__main__":
    main()
