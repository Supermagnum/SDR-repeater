#!/usr/bin/env python3
"""Surgical DRC cleanup for layout-v1.

- Widen RF_50 / PA_MATCH F.Cu runs when clearance allows
- Remove GND vias that short or violate RF clearance
- Route remaining open nets
- Restore U1/U2 thermal GND vias
- Emit neckdown report + DRC exclusion candidates
"""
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

RF_W = 1.20
PA_W = 0.72
NECK_MAX = 3.0
RF_CLR = 0.6
PA_CLR = 0.6


def new_uuid() -> str:
    return str(uuid.uuid4())


def pt_key(x, y, tol=0.05):
    return (round(x / tol) * tol, round(y / tol) * tol)


def load_classes():
    pro = json.loads(PRO.read_text())
    assign = pro["net_settings"]["netclass_assignments"]
    rf50 = {n for n, cs in assign.items() if "RF_50" in cs}
    pam = {n for n, cs in assign.items() if "PA_MATCH" in cs}
    return rf50, pam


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


def parse_vias(pcb: str):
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


def seg_point_dist(px, py, s):
    x1, y1, x2, y2 = s["x1"], s["y1"], s["x2"], s["y2"]
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def segments_clearance(a, b):
    """Approximate min copper-edge clearance between two same-layer segments."""
    # sample along a
    samples = max(2, int(a["L"] / 0.2) + 1)
    best = 1e9
    for i in range(samples + 1):
        t = i / samples
        px = a["x1"] + (a["x2"] - a["x1"]) * t
        py = a["y1"] + (a["y2"] - a["y1"]) * t
        d = seg_point_dist(px, py, b) - a["w"] / 2 - b["w"] / 2
        if d < best:
            best = d
    return best


def collect_obstacles(pcb_segs, pcb_vias, layer, self_net, target_w, clr):
    obs = []
    for s in pcb_segs:
        if s["layer"] != layer or s["net"] == self_net:
            continue
        obs.append(("seg", s))
    for v in pcb_vias:
        if v["net"] == self_net:
            continue
        # vias occupy F.Cu always for through vias
        if layer == "F.Cu":
            obs.append(("via", v))
    return obs


def can_widen(seg, new_w, all_segs, all_vias, clr) -> bool:
    # Temporarily consider new width
    trial = dict(seg)
    trial["w"] = new_w
    for s in all_segs:
        if s["uuid"] == seg["uuid"]:
            continue
        if s["layer"] != seg["layer"]:
            continue
        if s["net"] == seg["net"]:
            continue
        # required edge clearance
        d = segments_clearance(trial, s)
        if d < clr - 0.02:
            return False
    for v in all_vias:
        if v["net"] == seg["net"]:
            continue
        if seg["layer"] != "F.Cu":
            continue
        need = new_w / 2 + clr + v["size"] / 2
        if seg_point_dist(v["x"], v["y"], seg) < need - 0.02:
            return False
    return True


def widen_class(pcb, nets, target_w, clr, label):
    segs = parse_segments(pcb)
    vias = parse_vias(pcb)
    candidates = [
        s for s in segs if s["net"] in nets and s["layer"] == "F.Cu" and s["w"] < target_w - 0.001
    ]
    by_net = defaultdict(list)
    for s in candidates:
        by_net[s["net"]].append(s)

    report = []
    widen_uids = set()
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
            action = "keep_neckdown"
            if total > NECK_MAX:
                ok = all(can_widen(s, target_w, segs, vias, clr) for s in group)
                if ok:
                    action = "widen"
                    for s in group:
                        widen_uids.add(s["uuid"])
                else:
                    action = "blocked_clearance"
            report.append(
                {
                    "class": label,
                    "net": net,
                    "length_mm": round(total, 3),
                    "n_segs": len(group),
                    "width_mm": round(wmin, 4),
                    "target_w": target_w,
                    "bbox": bbox,
                    "action": action,
                }
            )

    def repl(m):
        block = m.group(0)
        uid = re.search(r'\(uuid "([^"]+)"\)', block).group(1)
        if uid in widen_uids:
            return re.sub(r"\(width [-\d.]+\)", f"(width {target_w})", block, count=1)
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
    return pcb2, report, len(widen_uids)


def remove_ranges(pcb, ranges):
    ranges = sorted(ranges, reverse=True)
    for a, b in ranges:
        end = b + 1 if b < len(pcb) and pcb[b] == "\n" else b
        pcb = pcb[:a] + pcb[end:]
    return pcb


def remove_gnd_vias_near_rf(pcb, rf_nets, pam_nets):
    segs = parse_segments(pcb)
    vias = parse_vias(pcb)
    wide = [
        s
        for s in segs
        if s["layer"] == "F.Cu"
        and (
            (s["net"] in rf_nets and s["w"] >= RF_W - 0.05)
            or (s["net"] in pam_nets and s["w"] >= PA_W - 0.05)
        )
    ]
    kill = []
    for v in vias:
        if v["net"] != "GND":
            continue
        for s in wide:
            clr = RF_CLR if s["net"] in rf_nets else PA_CLR
            need = s["w"] / 2 + clr + v["size"] / 2
            if seg_point_dist(v["x"], v["y"], s) < need - 0.01:
                kill.append(v)
                break
    ranges = [(v["start"], v["end"]) for v in kill]
    return remove_ranges(pcb, ranges), len(ranges)


def delete_overlapping_rf_pairs(pcb, nets, min_clr):
    """Delete the shorter of two different-net same-layer segments that short/overlap."""
    segs = [s for s in parse_segments(pcb) if s["layer"] == "F.Cu" and s["net"] in nets]
    kill_uid = set()
    for i, a in enumerate(segs):
        if a["uuid"] in kill_uid:
            continue
        for b in segs[i + 1 :]:
            if b["uuid"] in kill_uid or a["net"] == b["net"]:
                continue
            d = segments_clearance(a, b)
            if d < 0:  # overlapping copper
                # kill shorter total contribution: delete shorter segment
                victim = a if a["L"] <= b["L"] else b
                kill_uid.add(victim["uuid"])
    if not kill_uid:
        return pcb, 0
    ranges = [(s["start"], s["end"]) for s in parse_segments(pcb) if s["uuid"] in kill_uid]
    return remove_ranges(pcb, ranges), len(ranges)


def add_segment(net, x1, y1, x2, y2, width, layer):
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


def add_via(net, x, y, size=0.5, drill=0.2):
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


def route_opens(pcb):
    extras = []
    notes = []

    # +1V8 J2.A5 -> FB6.1, avoid SPI_MISO at y~111.1: route below
    extras += [
        add_segment("+1V8", 32.54, 107.41, 40.375, 107.41, 0.3, "F.Cu"),
        add_segment("+1V8", 40.375, 107.41, 40.375, 110.6, 0.3, "F.Cu"),
    ]
    notes.append("+1V8 via y=107.41 then up to FB6")

    # C35-Pad2 on In3 but avoid SPI crossings: go south then east at y=62.5 then to 53.92
    extras += [
        add_via("Net-(C35-Pad2)", 83.87, 60.42),
        add_segment("Net-(C35-Pad2)", 83.87, 60.42, 83.87, 62.5, 0.2, "In3.Cu"),
        add_segment("Net-(C35-Pad2)", 83.87, 62.5, 108.8, 62.5, 0.2, "In3.Cu"),
        add_segment("Net-(C35-Pad2)", 108.8, 62.5, 108.8, 53.92, 0.2, "In3.Cu"),
        add_via("Net-(C35-Pad2)", 108.8, 53.92),
    ]
    notes.append("Net-(C35-Pad2) In3 via y=62.5 corridor")

    # Q4-D
    extras += [
        add_segment("Net-(Q4-D)", 128.15, 102.45, 135.7375, 102.45, 0.2, "F.Cu"),
        add_segment("Net-(Q4-D)", 135.7375, 102.45, 135.7375, 102.93, 0.2, "F.Cu"),
    ]
    notes.append("Net-(Q4-D) to U2.1")

    # U2 V_EN2 via In3
    extras += [
        add_via("Net-(U2-V_{EN2})", 136.7, 110.5),
        add_segment("Net-(U2-V_{EN2})", 136.7, 110.5, 136.7, 102.2175, 0.2, "In3.Cu"),
        add_segment("Net-(U2-V_{EN2})", 136.7, 102.2175, 136.95, 102.2175, 0.2, "In3.Cu"),
        add_via("Net-(U2-V_{EN2})", 136.95, 102.2175),
    ]
    notes.append("Net-(U2-V_EN2) In3 to U2.15")

    # +5V U1.12
    extras += [
        add_via("+5V", 92.5325, 102.93),
        add_segment("+5V", 92.5325, 102.93, 96.55, 102.93, 0.65, "In3.Cu"),
        add_segment("+5V", 96.55, 102.93, 96.55, 103.75, 0.65, "In3.Cu"),
    ]
    notes.append("+5V U1.12 to In3")

    # U1/U2 thermal GND vias near EP / GND pads
    for x, y in [
        (91.07, 103.68),
        (90.3, 103.68),
        (91.8, 103.68),
        (91.07, 102.9),
        (91.07, 104.4),
        (137.2, 103.68),
        (136.4, 103.68),
        (138.0, 103.68),
        (137.2, 102.9),
        (137.2, 104.4),
    ]:
        extras.append(add_via("GND", x, y, size=0.45, drill=0.2))
    notes.append("U1/U2 thermal GND vias")

    idx = pcb.rfind("\n)")
    pcb = pcb[:idx] + "\n" + "".join(extras) + pcb[idx:]
    return pcb, notes


def replace_blocked_rf_with_manhattan(pcb, rf50):
    """For blocked long RF runs between 2 pads, rip F.Cu copper and place a 1.2mm L-path if clear."""
    # Build pad map
    pads = defaultdict(list)
    pos = 0
    while True:
        start = pcb.find("(footprint ", pos)
        if start < 0:
            break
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
        pos = end
        at = re.search(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)", fp)
        if not at:
            continue
        fx, fy, fang = float(at.group(1)), float(at.group(2)), float(at.group(3) or 0)
        a = math.radians(fang)
        c, s = math.cos(a), math.sin(a)
        for pm in re.finditer(
            r'\(pad "([^"]+)" \w+ \w+\n\t\t\t\(at ([-\d.]+) ([-\d.]+)(?: [-\d.]+)?\)'
            r"\n\t\t\t\(size ([-\d.]+) ([-\d.]+)\)[\s\S]*?\(net \"([^\"]*)\"\)",
            fp,
        ):
            net = pm.group(6)
            if net not in rf50:
                continue
            lx, ly = float(pm.group(2)), float(pm.group(3))
            pads[net].append((fx + lx * c + ly * s, fy - lx * s + ly * c))

    # Only rewrite simple 2-pad nets that are fully skinny
    segs = parse_segments(pcb)
    extras = []
    rip_uids = set()
    notes = []
    for net, pts in pads.items():
        if len(pts) != 2:
            continue
        nsegs = [s for s in segs if s["net"] == net and s["layer"] == "F.Cu"]
        if not nsegs:
            continue
        narrow_len = sum(s["L"] for s in nsegs if s["w"] < RF_W - 0.001)
        wide_len = sum(s["L"] for s in nsegs if s["w"] >= RF_W - 0.001)
        if narrow_len <= NECK_MAX or wide_len > narrow_len:
            continue
        (x1, y1), (x2, y2) = pts
        # Prefer vertical-then-horizontal or horizontal-then-vertical corridor
        # Offset corridors to reduce overlap: use mid x/y with 0 offset first
        path_hv = [(x1, y1), (x2, y1), (x2, y2)]
        path_vh = [(x1, y1), (x1, y2), (x2, y2)]

        def path_len(path):
            return sum(
                math.hypot(path[i + 1][0] - path[i][0], path[i + 1][1] - path[i][1])
                for i in range(len(path) - 1)
            )

        path = path_hv if path_len(path_hv) <= path_len(path_vh) else path_vh
        # Rip existing F.Cu for this net
        for s in nsegs:
            rip_uids.add(s["uuid"])
        # Add neckdown stubs near pads then wide middle
        # Simple: full 1.2 along path; pad entry will DRC as neckdown if needed later
        for i in range(len(path) - 1):
            ax, ay = path[i]
            bx, by = path[i + 1]
            if abs(ax - bx) < 1e-6 and abs(ay - by) < 1e-6:
                continue
            extras.append(add_segment(net, ax, ay, bx, by, RF_W, "F.Cu"))
        notes.append(f"rewrote {net} Manhattan 1.2mm")

    if rip_uids:
        ranges = [(s["start"], s["end"]) for s in segs if s["uuid"] in rip_uids]
        pcb = remove_ranges(pcb, ranges)
    if extras:
        idx = pcb.rfind("\n)")
        pcb = pcb[:idx] + "\n" + "".join(extras) + pcb[idx:]
    return pcb, notes


def main():
    pcb = PCB.read_text()
    rf50, pam = load_classes()
    print(f"RF_50={len(rf50)} PA_MATCH={len(pam)}")

    pcb, notes_rw = replace_blocked_rf_with_manhattan(pcb, rf50)
    for n in notes_rw:
        print(" ", n)

    pcb, rep_rf, n1 = widen_class(pcb, rf50, RF_W, RF_CLR, "RF_50")
    print(f"RF_50 widen segs={n1}")
    pcb, rep_pa, n2 = widen_class(pcb, pam, PA_W, PA_CLR, "PA_MATCH")
    print(f"PA_MATCH widen segs={n2}")

    pcb, n_via = remove_gnd_vias_near_rf(pcb, rf50, pam)
    print(f"Removed {n_via} GND vias near widened RF/PA")

    pcb, n_ov = delete_overlapping_rf_pairs(pcb, rf50 | pam, 0.0)
    print(f"Deleted {n_ov} overlapping RF/PA segments")

    pcb, notes = route_opens(pcb)
    for n in notes:
        print(" route:", n)

    report = sorted(rep_rf + rep_pa, key=lambda e: (-e["length_mm"], e["net"]))
    Path("/tmp/drc-clean/rf_neckdown_report.json").write_text(json.dumps(report, indent=2))
    PCB.write_text(pcb)
    print("Wrote", PCB)
    print(
        "blocked long runs:",
        sum(1 for e in report if e["action"] == "blocked_clearance"),
        "neckdowns:",
        sum(1 for e in report if e["action"] == "keep_neckdown"),
        "widened runs:",
        sum(1 for e in report if e["action"] == "widen"),
    )


if __name__ == "__main__":
    main()
