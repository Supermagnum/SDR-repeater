#!/usr/bin/env python3
"""Fix layout-v1 DRC: L3 already patched; widen RF_50; remove shorting vias; route opens."""
from __future__ import annotations

import json
import math
import re
import uuid
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
PRO = ROOT / "sdr-repeater.kicad_pro"
DRC_JSON = Path("/tmp/drc-clean/drc1.json")

RF_W = 1.20
NECK_MAX_RUN = 3.0


def new_uuid() -> str:
    return str(uuid.uuid4())


def pt_key(x: float, y: float, tol: float = 0.05):
    return (round(x / tol) * tol, round(y / tol) * tol)


def load_rf50() -> set[str]:
    pro = json.loads(PRO.read_text())
    return {
        n
        for n, cs in pro["net_settings"]["netclass_assignments"].items()
        if "RF_50" in cs
    }


def parse_segments(pcb: str):
    segs = []
    for m in re.finditer(
        r"(\t\(segment\n"
        r"\t\t\(start ([-\d.]+) ([-\d.]+)\)\n"
        r"\t\t\(end ([-\d.]+) ([-\d.]+)\)\n"
        r"\t\t\(width ([-\d.]+)\)\n"
        r"\t\t\(layer \"([^\"]+)\"\)\n"
        r"\t\t\(net \"([^\"]*)\"\)\n"
        r"\t\t\(uuid \"([^\"]+)\"\)\n"
        r"\t\))",
        pcb,
    ):
        block, x1, y1, x2, y2, w, layer, net, uid = m.groups()
        segs.append(
            {
                "block": block,
                "start": m.start(1),
                "end": m.end(1),
                "x1": float(x1),
                "y1": float(y1),
                "x2": float(x2),
                "y2": float(y2),
                "w": float(w),
                "layer": layer,
                "net": net,
                "uuid": uid,
                "L": math.hypot(float(x2) - float(x1), float(y2) - float(y1)),
            }
        )
    return segs


def contiguous_groups(segs):
    parent = list(range(len(segs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    endpoints = defaultdict(list)
    for i, s in enumerate(segs):
        endpoints[pt_key(s["x1"], s["y1"])].append(i)
        endpoints[pt_key(s["x2"], s["y2"])].append(i)
    for ids in endpoints.values():
        for j in ids[1:]:
            union(ids[0], j)
    groups = defaultdict(list)
    for i, s in enumerate(segs):
        groups[find(i)].append(s)
    return list(groups.values())


def widen_rf50(pcb: str, rf50: set[str]) -> tuple[str, list]:
    segs = [
        s
        for s in parse_segments(pcb)
        if s["net"] in rf50 and s["layer"] == "F.Cu" and s["w"] < RF_W - 0.001
    ]
    report = []
    widen_uuids = set()
    # Group per net
    by_net = defaultdict(list)
    for s in segs:
        by_net[s["net"]].append(s)
    for net, nsegs in by_net.items():
        for group in contiguous_groups(nsegs):
            total = sum(s["L"] for s in group)
            wmin = min(s["w"] for s in group)
            bbox = (
                min(min(s["x1"], s["x2"]) for s in group),
                min(min(s["y1"], s["y2"]) for s in group),
                max(max(s["x1"], s["x2"]) for s in group),
                max(max(s["y1"], s["y2"]) for s in group),
            )
            entry = {
                "net": net,
                "length_mm": round(total, 3),
                "n_segs": len(group),
                "width_mm": round(wmin, 4),
                "bbox": bbox,
                "action": "widen" if total > NECK_MAX_RUN else "keep_neckdown",
            }
            report.append(entry)
            if total > NECK_MAX_RUN:
                for s in group:
                    widen_uuids.add(s["uuid"])

    # Apply widen by uuid replace width in matching blocks
    def repl(m):
        block = m.group(0)
        uid = re.search(r'\(uuid "([^"]+)"\)', block).group(1)
        if uid in widen_uuids:
            return re.sub(r"\(width [-\d.]+\)", f"(width {RF_W})", block, count=1)
        return block

    pcb2 = re.sub(
        r"\t\(segment\n"
        r"\t\t\(start [-\d.]+ [-\d.]+\)\n"
        r"\t\t\(end [-\d.]+ [-\d.]+\)\n"
        r"\t\t\(width [-\d.]+\)\n"
        r"\t\t\(layer \"[^\"]+\"\)\n"
        r"\t\t\(net \"[^\"]*\"\)\n"
        r"\t\t\(uuid \"[^\"]+\"\)\n"
        r"\t\)",
        repl,
        pcb,
    )
    report.sort(key=lambda e: (-e["length_mm"], e["net"]))
    return pcb2, report


def via_blocks(pcb: str):
    vias = []
    for m in re.finditer(
        r"(\t\(via\n"
        r"\t\t\(at ([-\d.]+) ([-\d.]+)\)\n"
        r"\t\t\(size ([-\d.]+)\)\n"
        r"\t\t\(drill ([-\d.]+)\)\n"
        r"\t\t\(layers \"([^\"]+)\" \"([^\"]+)\"\)\n"
        r"(?:\t\t\(capping yes\)\n)?"
        r"\t\t\(net \"([^\"]*)\"\)\n"
        r"\t\t\(uuid \"([^\"]+)\"\)\n"
        r"\t\))",
        pcb,
    ):
        block, x, y, size, drill, la, lb, net, uid = m.groups()
        vias.append(
            {
                "block": block,
                "start": m.start(1),
                "end": m.end(1),
                "x": float(x),
                "y": float(y),
                "size": float(size),
                "net": net,
                "uuid": uid,
            }
        )
    return vias


def remove_shorting_gnd_vias(pcb: str, drc_path: Path) -> tuple[str, int]:
    if not drc_path.exists():
        return pcb, 0
    d = json.loads(drc_path.read_text())
    kill_uuid = set()
    kill_pos = set()
    for v in d.get("violations", []):
        if v.get("type") != "shorting_items":
            continue
        items = v.get("items", [])
        # Prefer deleting GND via when it shorts to non-GND
        gnd_vias = []
        other = []
        for it in items:
            desc = it["description"]
            if desc.startswith("Via [GND]"):
                gnd_vias.append(it)
            else:
                other.append(it)
        if gnd_vias and other:
            for gv in gnd_vias:
                kill_uuid.add(gv.get("uuid"))
                kill_pos.add((round(gv["pos"]["x"], 4), round(gv["pos"]["y"], 4)))
        elif len(items) == 2 and all(i["description"].startswith("Via ") for i in items):
            # via-via: if one is GND delete GND; else delete first
            chosen = None
            for it in items:
                if "[GND]" in it["description"]:
                    chosen = it
                    break
            if chosen is None:
                chosen = items[0]
            kill_uuid.add(chosen.get("uuid"))
            kill_pos.add((round(chosen["pos"]["x"], 4), round(chosen["pos"]["y"], 4)))

    vias = via_blocks(pcb)
    remove_ranges = []
    for v in vias:
        pos = (round(v["x"], 4), round(v["y"], 4))
        if v["uuid"] in kill_uuid or (v["net"] == "GND" and pos in kill_pos):
            remove_ranges.append((v["start"], v["end"]))
    remove_ranges.sort(reverse=True)
    pcb2 = pcb
    for a, b in remove_ranges:
        # also drop trailing newline if present
        end = b
        if end < len(pcb2) and pcb2[end] == "\n":
            end += 1
        pcb2 = pcb2[:a] + pcb2[end:]
    return pcb2, len(remove_ranges)


def remove_vias_too_close_to_rf(pcb: str, rf50: set[str], min_center_dist: float = 1.5) -> tuple[str, int]:
    """Remove GND stitch vias whose copper would violate RF_50 clearance after widen."""
    segs = [
        s
        for s in parse_segments(pcb)
        if s["net"] in rf50 and s["layer"] == "F.Cu" and s["w"] >= RF_W - 0.05
    ]
    vias = [v for v in via_blocks(pcb) if v["net"] == "GND"]

    def seg_dist(vx, vy, s):
        # distance from point to segment centerline
        x1, y1, x2, y2 = s["x1"], s["y1"], s["x2"], s["y2"]
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        if L2 < 1e-12:
            return math.hypot(vx - x1, vy - y1)
        t = max(0.0, min(1.0, ((vx - x1) * dx + (vy - y1) * dy) / L2))
        px, py = x1 + t * dx, y1 + t * dy
        return math.hypot(vx - px, vy - py)

    kill = []
    for v in vias:
        for s in segs:
            # required center distance: track_half + clearance + via_radius
            need = s["w"] / 2 + 0.6 + v["size"] / 2
            if seg_dist(v["x"], v["y"], s) < need - 0.01:
                kill.append(v)
                break
    kill_uuid = {v["uuid"] for v in kill}
    remove_ranges = [(v["start"], v["end"]) for v in vias if v["uuid"] in kill_uuid]
    remove_ranges.sort(reverse=True)
    pcb2 = pcb
    for a, b in remove_ranges:
        end = b + 1 if b < len(pcb2) and pcb2[b] == "\n" else b
        pcb2 = pcb2[:a] + pcb2[end:]
    return pcb2, len(remove_ranges)


def add_segment(net: str, x1, y1, x2, y2, width: float, layer: str) -> str:
    return (
        f'\t(segment\n'
        f'\t\t(start {x1:.4f} {y1:.4f})\n'
        f'\t\t(end {x2:.4f} {y2:.4f})\n'
        f'\t\t(width {width})\n'
        f'\t\t(layer "{layer}")\n'
        f'\t\t(net "{net}")\n'
        f'\t\t(uuid "{new_uuid()}")\n'
        f'\t)\n'
    )


def add_via(net: str, x, y, size=0.6, drill=0.3) -> str:
    return (
        f'\t(via\n'
        f'\t\t(at {x:.4f} {y:.4f})\n'
        f'\t\t(size {size})\n'
        f'\t\t(drill {drill})\n'
        f'\t\t(layers "F.Cu" "B.Cu")\n'
        f'\t\t(net "{net}")\n'
        f'\t\t(uuid "{new_uuid()}")\n'
        f'\t)\n'
    )


def route_opens(pcb: str) -> tuple[str, list]:
    """Add simple Manhattan routes for known open nets from Part B/C leftovers."""
    notes = []
    extras = []

    # +1V8: J2 A5 (32.54,107.41) to FB6 pad1 (40.375,110.6) — locked FB6/J2
    extras.append(add_segment("+1V8", 32.54, 107.41, 32.54, 110.6, 0.3, "F.Cu"))
    extras.append(add_segment("+1V8", 32.54, 110.6, 40.375, 110.6, 0.3, "F.Cu"))
    notes.append("+1V8 J2.A5 -> FB6.1 on F.Cu")

    # Net-(C35-Pad2): U4.1 (83.87,60.42) to C35.2 (108.8,53.92) on In3
    extras.append(add_via("Net-(C35-Pad2)", 83.87, 60.42, size=0.5, drill=0.2))
    extras.append(add_segment("Net-(C35-Pad2)", 83.87, 60.42, 83.87, 53.92, 0.2, "In3.Cu"))
    extras.append(add_segment("Net-(C35-Pad2)", 83.87, 53.92, 108.8, 53.92, 0.2, "In3.Cu"))
    extras.append(add_via("Net-(C35-Pad2)", 108.8, 53.92, size=0.5, drill=0.2))
    notes.append("Net-(C35-Pad2) U4.1 -> C35.2 via In3")

    # Net-(Q4-D): closest track (128.15,102.45) to U2.1 (135.7375,102.93)
    extras.append(add_segment("Net-(Q4-D)", 128.15, 102.45, 135.7375, 102.45, 0.2, "F.Cu"))
    extras.append(add_segment("Net-(Q4-D)", 135.7375, 102.45, 135.7375, 102.93, 0.2, "F.Cu"))
    notes.append("Net-(Q4-D) (128.15,102.45) -> U2.1")

    # Net-(U2-V_EN2): existing F.Cu ends (136.7,110.5); pad15 (136.95,102.2175).
    # Drop to In3 inside can per option (b).
    extras.append(add_via("Net-(U2-V_{EN2})", 136.7, 110.5, size=0.5, drill=0.2))
    extras.append(add_segment("Net-(U2-V_{EN2})", 136.7, 110.5, 136.7, 102.2175, 0.2, "In3.Cu"))
    extras.append(add_segment("Net-(U2-V_{EN2})", 136.7, 102.2175, 136.95, 102.2175, 0.2, "In3.Cu"))
    extras.append(add_via("Net-(U2-V_{EN2})", 136.95, 102.2175, size=0.5, drill=0.2))
    notes.append("Net-(U2-V_EN2) In3 into SH4 to U2.15")

    # +5V: In3 near (96.55,103.75) to U1.12 (92.5325,102.93)
    extras.append(add_via("+5V", 92.5325, 102.93, size=0.5, drill=0.2))
    extras.append(add_segment("+5V", 92.5325, 102.93, 96.55, 102.93, 0.65, "In3.Cu"))
    extras.append(add_segment("+5V", 96.55, 102.93, 96.55, 103.75, 0.65, "In3.Cu"))
    notes.append("+5V U1.12 via to In3 spine")

    if not pcb.endswith("\n"):
        pcb += "\n"
    idx = pcb.rfind("\n)")
    if idx < 0:
        raise RuntimeError("cannot find PCB closing paren")
    pcb = pcb[:idx] + "\n" + "".join(extras) + pcb[idx:]
    return pcb, notes


def fix_u2_coords(pcb: str) -> str:
    """Refine open-net routes using actual U2 pad centers."""
    idx = pcb.find('(property "Reference" "U2"')
    if idx < 0:
        return pcb
    start = pcb.rfind("(footprint", 0, idx)
    depth = 0
    for i, ch in enumerate(pcb[start:], start):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    fp = pcb[start:end]
    at = re.search(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)", fp)
    fx, fy = float(at.group(1)), float(at.group(2))
    fang = float(at.group(3) or 0)
    pads = {}
    for m in re.finditer(
        r'\(pad "([^"]+)" \w+ \w+\n\t\t\t\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)',
        fp,
    ):
        pads[m.group(1)] = (float(m.group(2)), float(m.group(3)))

    def abs_pad(name):
        lx, ly = pads[name]
        # KiCad footprint rotation is clockwise
        a = math.radians(fang)
        # CW: x' = x*cos + y*sin; y' = -x*sin + y*cos
        c, s = math.cos(a), math.sin(a)
        return fx + lx * c + ly * s, fy - lx * s + ly * c

    print("U2 at", fx, fy, fang, "pads", {k: abs_pad(k) for k in ("1", "15", "12") if k in pads})
    return pcb


def main():
    pcb = PCB.read_text()
    rf50 = load_rf50()
    print(f"RF_50 nets: {len(rf50)}")

    pcb, n_short = remove_shorting_gnd_vias(pcb, DRC_JSON)
    print(f"Removed {n_short} shorting vias")

    pcb, report = widen_rf50(pcb, rf50)
    n_widen = sum(1 for e in report if e["action"] == "widen")
    n_keep = sum(1 for e in report if e["action"] == "keep_neckdown")
    print(f"RF_50 narrow runs: {len(report)} (widen {n_widen}, keep neckdown {n_keep})")
    Path("/tmp/drc-clean/rf50_neckdowns.json").write_text(json.dumps(report, indent=2))

    pcb, n_clr = remove_vias_too_close_to_rf(pcb, rf50)
    print(f"Removed {n_clr} GND vias too close to widened RF_50")

    fix_u2_coords(pcb)
    pcb, notes = route_opens(pcb)
    for n in notes:
        print(" route:", n)

    PCB.write_text(pcb)
    print("Wrote", PCB)


if __name__ == "__main__":
    main()
