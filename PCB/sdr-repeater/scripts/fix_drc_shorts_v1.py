#!/usr/bin/env python3
"""Surgical DRC short cleanup for layout-v1 (no mass via flood).

Preserves RF_IN alley (y=78.5) and RF_50_LONG length-gate intent.
Locked SH/J/FB/holes/outline untouched. No backplane/SDR-lib edits.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import uuid
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
WORK = Path("/tmp/sdr-drc-fix")
WORK.mkdir(parents=True, exist_ok=True)

RF50 = 1.20
NECK = 0.20


def new_uuid() -> str:
    return str(uuid.uuid4())


def segment_sexpr(x0, y0, x1, y1, width, layer, net) -> str:
    return (
        f"\t(segment\n"
        f"\t\t(start {x0:.6f} {y0:.6f})\n"
        f"\t\t(end {x1:.6f} {y1:.6f})\n"
        f"\t\t(width {width:.4f})\n"
        f'\t\t(layer "{layer}")\n'
        f'\t\t(net "{net}")\n'
        f'\t\t(uuid "{new_uuid()}")\n'
        f"\t)\n"
    )


def via_sexpr(x, y, net, size=0.60, drill=0.30) -> str:
    return (
        "\t(via\n"
        f"\t\t(at {x:.6f} {y:.6f})\n"
        f"\t\t(size {size:.4f})\n"
        f"\t\t(drill {drill:.4f})\n"
        '\t\t(layers "F.Cu" "B.Cu")\n'
        f'\t\t(net "{net}")\n'
        f'\t\t(uuid "{new_uuid()}")\n'
        "\t)\n"
    )


def insert_before_close(pcb_text: str, block: str) -> str:
    idx = pcb_text.rstrip().rfind(")")
    return pcb_text[:idx] + block + pcb_text[idx:]


def rip_net_copper(pcb_text: str, net: str) -> str:
    def drop_blocks(text: str, keyword: str) -> str:
        out: list[str] = []
        cursor = 0
        token = f"\n\t({keyword}\n"
        while True:
            idx = text.find(token, cursor)
            if idx < 0:
                out.append(text[cursor:])
                break
            start = idx + 1
            depth = 0
            end = len(text)
            for j in range(start, len(text)):
                if text[j] == "(":
                    depth += 1
                elif text[j] == ")":
                    depth -= 1
                    if depth == 0:
                        end = j + 1
                        break
            body = text[start:end]
            if f'(net "{net}")' in body:
                out.append(text[cursor:idx])
            else:
                out.append(text[cursor:end])
            cursor = end
        return "".join(out)

    text = drop_blocks(pcb_text, "segment")
    text = drop_blocks(text, "arc")
    text = drop_blocks(text, "via")
    return text


def delete_via_at(pcb_text: str, x: float, y: float, tol: float = 0.05) -> tuple[str, int]:
    out: list[str] = []
    cursor = 0
    removed = 0
    token = "\n\t(via\n"
    while True:
        idx = pcb_text.find(token, cursor)
        if idx < 0:
            out.append(pcb_text[cursor:])
            break
        start = idx + 1
        depth = 0
        end = len(pcb_text)
        for j in range(start, len(pcb_text)):
            if pcb_text[j] == "(":
                depth += 1
            elif pcb_text[j] == ")":
                depth -= 1
                if depth == 0:
                    end = j + 1
                    break
        body = pcb_text[start:end]
        drop = False
        at = re.search(r"\(at ([-\d.]+) ([-\d.]+)\)", body)
        if at and abs(float(at.group(1)) - x) <= tol and abs(float(at.group(2)) - y) <= tol:
            drop = True
            removed += 1
        if drop:
            out.append(pcb_text[cursor:idx])
        else:
            out.append(pcb_text[cursor:end])
        cursor = end
    return "".join(out), removed


def delete_segment_approx(pcb_text, x0, y0, x1, y1, net, tol=0.05):
    out: list[str] = []
    cursor = 0
    removed = 0
    token = "\n\t(segment\n"
    while True:
        idx = pcb_text.find(token, cursor)
        if idx < 0:
            out.append(pcb_text[cursor:])
            break
        start = idx + 1
        depth = 0
        end = len(pcb_text)
        for j in range(start, len(pcb_text)):
            if pcb_text[j] == "(":
                depth += 1
            elif pcb_text[j] == ")":
                depth -= 1
                if depth == 0:
                    end = j + 1
                    break
        body = pcb_text[start:end]
        drop = False
        if f'(net "{net}")' in body:
            sm = re.search(
                r"\(start ([-\d.]+) ([-\d.]+)\)\s*\(end ([-\d.]+) ([-\d.]+)\)", body
            )
            if sm:
                a = (float(sm.group(1)), float(sm.group(2)))
                b = (float(sm.group(3)), float(sm.group(4)))
                t0, t1 = (x0, y0), (x1, y1)
                if (
                    abs(a[0] - t0[0]) <= tol
                    and abs(a[1] - t0[1]) <= tol
                    and abs(b[0] - t1[0]) <= tol
                    and abs(b[1] - t1[1]) <= tol
                ) or (
                    abs(a[0] - t1[0]) <= tol
                    and abs(a[1] - t1[1]) <= tol
                    and abs(b[0] - t0[0]) <= tol
                    and abs(b[1] - t0[1]) <= tol
                ):
                    drop = True
                    removed += 1
        if drop:
            out.append(pcb_text[cursor:idx])
        else:
            out.append(pcb_text[cursor:end])
        cursor = end
    return "".join(out), removed


def emit_tapered_path(block, pts, trunk_w, net, taper_w=NECK, taper_len=2.0) -> float:
    clean = [pts[0]]
    for p in pts[1:]:
        if math.hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) > 1e-4:
            clean.append(p)
    if len(clean) < 2:
        return 0.0
    plen = sum(
        math.hypot(clean[i + 1][0] - clean[i][0], clean[i + 1][1] - clean[i][1])
        for i in range(len(clean) - 1)
    )
    if plen <= 2.0 + 1e-6:
        for i in range(len(clean) - 1):
            block.append(segment_sexpr(*clean[i], *clean[i + 1], taper_w, "F.Cu", net))
        return plen

    edges = []
    dist = 0.0
    for i in range(len(clean) - 1):
        p0, p1 = clean[i], clean[i + 1]
        L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        edges.append((p0, p1, dist, dist + L, L))
        dist += L

    def point_at(d: float):
        for p0, p1, a, b, L in edges:
            if d <= b + 1e-9:
                if L < 1e-12:
                    return p0
                t = (d - a) / L
                return (p0[0] + t * (p1[0] - p0[0]), p0[1] + t * (p1[1] - p0[1]))
        return edges[-1][1]

    tlen = min(taper_len, plen * 0.45)
    cuts = {0.0, plen, tlen, max(0.0, plen - tlen)}
    for _, _, a, b, _ in edges:
        cuts.add(a)
        cuts.add(b)
    cuts_sorted = sorted(cuts)
    for i in range(len(cuts_sorted) - 1):
        d0, d1 = cuts_sorted[i], cuts_sorted[i + 1]
        if d1 - d0 < 1e-4:
            continue
        q0, q1 = point_at(d0), point_at(d1)
        mid = 0.5 * (d0 + d1)
        w = taper_w if (mid <= tlen or mid >= plen - tlen) else trunk_w
        block.append(segment_sexpr(q0[0], q0[1], q1[0], q1[1], w, "F.Cu", net))
    return plen


def parse_segments(pcb: str):
    segs = []
    for m in re.finditer(
        r"\t\(segment\n"
        r"\t\t\(start ([-\d.]+) ([-\d.]+)\)\n"
        r"\t\t\(end ([-\d.]+) ([-\d.]+)\)\n"
        r"\t\t\(width ([-\d.]+)\)\n"
        r'\t\t\(layer "([^"]+)"\)\n'
        r'\t\t\(net "([^"]*)"\)\n',
        pcb,
    ):
        segs.append(
            {
                "x1": float(m.group(1)),
                "y1": float(m.group(2)),
                "x2": float(m.group(3)),
                "y2": float(m.group(4)),
                "w": float(m.group(5)),
                "layer": m.group(6),
                "net": m.group(7),
            }
        )
    return segs


def parse_vias(pcb: str):
    vias = []
    for m in re.finditer(
        r"\t\(via\n"
        r"\t\t\(at ([-\d.]+) ([-\d.]+)\)\n"
        r"\t\t\(size ([-\d.]+)\)\n"
        r"\t\t\(drill ([-\d.]+)\)\n"
        r'\t\t\(layers "([^"]+)" "([^"]+)"\)\n'
        r"(?:\t\t\(capping yes\)\n)?"
        r'\t\t\(net "([^"]*)"\)\n',
        pcb,
    ):
        vias.append({"x": float(m.group(1)), "y": float(m.group(2)), "size": float(m.group(3)), "net": m.group(7)})
    return vias


def seg_point_dist(px, py, s) -> float:
    x1, y1, x2, y2 = s["x1"], s["y1"], s["x2"], s["y2"]
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def copper_keepout_ok(x, y, segs, vias, keepout_to_track_edge=0.55, via_pitch=1.0) -> bool:
    for s in segs:
        if s["net"] == "GND":
            continue
        # distance to copper edge
        if seg_point_dist(x, y, s) - s["w"] / 2 < keepout_to_track_edge + 0.30:
            return False
    for v in vias:
        if math.hypot(v["x"] - x, v["y"] - y) < via_pitch:
            return False
    return True


def fix_shorts(pcb: str) -> str:
    notes = []

    # --- easy via deletes ---
    for x, y, label in [
        (148.659705, 69.387414, "SPI_CLK"),
        (95.234167, 98.48, "U11-PUP"),
    ]:
        pcb, n = delete_via_at(pcb, x, y)
        notes.append(f"removed {n} GND via near {label}")

    # --- C26 stub across C27 ---
    pcb, n = delete_segment_approx(pcb, 142.0, 86.5, 140.425, 86.5, "Net-(C26-Pad2)")
    notes.append(f"removed {n} C26-over-C27 stub")

    # --- PA_VHF_OUT: east approach into U8.pad2 (avoid GND pad column) ---
    net = "PA_VHF_OUT"
    pcb = rip_net_copper(pcb, net)
    block: list[str] = []
    L = emit_tapered_path(
        block,
        [
            (141.975, 86.500),  # C27.2
            (141.200, 86.500),
            (141.200, 58.750),
            (138.500, 58.750),
            (136.3125, 58.750),  # U8.pad2
        ],
        RF50,
        net,
    )
    notes.append(f"{net} len={L:.2f}")
    pcb = insert_before_close(pcb, "".join(block))

    # --- RF1: east out of U6.pad2, north, into U8.pad28 from north ---
    net = "RF1"
    pcb = rip_net_copper(pcb, net)
    block = []
    L = emit_tapered_path(
        block,
        [
            (130.3125, 64.750),  # U6.pad2
            (132.200, 64.750),
            (132.200, 55.800),
            (133.750, 55.800),
            (133.750, 57.6875),  # U8.pad28
        ],
        RF50,
        net,
    )
    notes.append(f"{net} len={L:.2f}")
    pcb = insert_before_close(pcb, "".join(block))

    # --- RF-antenna: south of U3 NC pad5 ---
    net = "RF-antenna"
    pcb = rip_net_copper(pcb, net)
    block = []
    L = emit_tapered_path(
        block,
        [
            (154.460, 67.665),  # U3.pad6
            (154.460, 72.500),
            (164.795, 72.500),
            (164.795, 78.000),
            (166.200, 78.000),  # J1
        ],
        RF50,
        net,
    )
    notes.append(f"{net} len={L:.2f}")
    pcb = insert_before_close(pcb, "".join(block))

    # --- VHF/UHF-OUT: trunk along filter row (south of C33/C34), stubs north into signal pads ---
    net = "VHF{slash}UHF-OUT"
    pcb = rip_net_copper(pcb, net)
    block = []
    L = emit_tapered_path(
        block,
        [
            (137.625, 52.000),  # FL1.3
            (139.039, 53.414),
            (147.960, 58.000),
            (151.7875, 58.000),  # L13.2
            (154.460, 58.000),
            (154.460, 62.335),  # U3.1
        ],
        RF50,
        net,
    )
    # short stubs into C33.2 / C34.2 from the south (signal pads), neck only
    for pad in [(149.000, 59.725), (152.500, 59.725)]:
        emit_tapered_path(
            block,
            [(pad[0], 58.000), pad],
            RF50,
            net,
            taper_w=NECK,
            taper_len=2.0,
        )
    notes.append(f"{net} len={L:.2f}+stubs")
    pcb = insert_before_close(pcb, "".join(block))

    # --- VHF: C28 jog west of SH1 pad ---
    net = "VHF"
    pcb = rip_net_copper(pcb, net)
    block = []
    emit_tapered_path(
        block,
        [
            (125.6875, 59.250),  # U7.pad2
            (124.600, 58.162),
            (124.438, 58.000),
            (122.787, 58.000),  # L11.1
        ],
        RF50,
        net,
    )
    emit_tapered_path(
        block,
        [(124.438, 58.000), (124.500, 58.000), (124.500, 51.225)],  # C29.1
        0.30,
        net,
        taper_w=0.30,
        taper_len=0.5,
    )
    emit_tapered_path(
        block,
        [
            (122.787, 58.000),
            (117.200, 58.000),
            (117.200, 51.225),
            (118.500, 51.225),  # C28.1
        ],
        0.30,
        net,
        taper_w=0.30,
        taper_len=0.5,
    )
    notes.append("VHF clear of SH1")
    pcb = insert_before_close(pcb, "".join(block))

    # --- PA_UHF_IN: vertical on C1.pad1 x=91.92 (west of U1) ---
    net = "PA_UHF_IN"
    pcb = rip_net_copper(pcb, net)
    block = []
    L = emit_tapered_path(
        block,
        [
            (102.7575, 111.930),  # U5.pad2
            (100.7575, 111.930),
            (91.920, 111.930),
            (91.920, 50.920),  # C1.pad1
        ],
        RF50,
        net,
    )
    notes.append(f"{net} len={L:.2f}")
    pcb = insert_before_close(pcb, "".join(block))

    # --- RF_IN: alley y=78.5, west outside SH3, north-to-south into U10 (avoid L15/L16) ---
    net = "RF_IN"
    pcb = rip_net_copper(pcb, net)
    block = []
    L = emit_tapered_path(
        block,
        [
            (122.620, 72.000),  # C12
            (122.620, 74.000),
            (122.620, 78.500),
            (117.500, 78.500),
            (84.000, 78.500),
            (84.000, 96.180),
            (86.0625, 96.180),  # U10.pad2
        ],
        RF50,
        net,
    )
    notes.append(f"{net} len={L:.2f}")
    pcb = insert_before_close(pcb, "".join(block))

    for n in notes:
        print(n)
    return pcb


def stitch_gnd_conservative(pcb: str, max_add: int = 80) -> str:
    """Add a few GND vias near obvious island pads, far from non-GND copper."""
    segs = [s for s in parse_segments(pcb) if s["layer"] == "F.Cu"]
    vias = parse_vias(pcb)
    gnd_vias = [v for v in vias if v["net"] == "GND"]

    # Candidate points from DRC-ish hotspots: near bus caps / U13 / can corners
    # plus grid samples beside existing GND pads lacking vias.
    candidates = []
    # Bus / digital apron
    for x in [42.5, 44.0, 46.5, 48.5, 50.5]:
        for y in [90.5, 93.0, 95.5, 98.0, 100.5, 103.0, 107.5, 109.5]:
            candidates.append((x, y))
    # Can-adjacent stitch (outside RF alleys)
    for x, y in [
        (72.5, 40.0),
        (72.5, 60.0),
        (72.5, 95.0),
        (72.5, 115.0),
        (116.0, 40.0),
        (160.0, 40.0),
        (160.0, 90.0),
        (110.0, 35.0),
        (110.0, 40.0),
        (150.0, 35.0),
        (80.0, 90.0),
        (80.0, 105.0),
        (80.0, 115.0),
        (145.0, 75.0),
        (155.0, 75.0),
    ]:
        candidates.append((x, y))

    added = []
    block = []
    existing = list(gnd_vias)
    for x, y in candidates:
        if not copper_keepout_ok(x, y, segs, existing, keepout_to_track_edge=0.85, via_pitch=1.2):
            continue
        block.append(via_sexpr(x, y, "GND"))
        existing.append({"x": x, "y": y, "size": 0.6, "net": "GND"})
        added.append((x, y))
        if len(added) >= max_add:
            break
    print(f"added {len(added)} conservative GND vias")
    if block:
        pcb = insert_before_close(pcb, "".join(block))
    return pcb


def run_drc(board: Path, out_json: Path) -> dict:
    cmd = [
        "kicad-cli",
        "pcb",
        "drc",
        "--refill-zones",
        "--save-board",
        "--format",
        "json",
        "--output",
        str(out_json),
        str(board),
    ]
    subprocess.run(cmd, check=False, capture_output=True, text=True)
    return json.loads(out_json.read_text())


def summarize(drc: dict) -> dict:
    v = drc.get("violations", [])
    u = drc.get("unconnected_items", [])
    c = Counter(x.get("type") for x in v)
    return {
        "violations": len(v),
        "shorts": c.get("shorting_items", 0),
        "courtyards": c.get("courtyards_overlap", 0),
        "unconnected": len(u),
        "clearance": c.get("clearance", 0),
        "track_width": c.get("track_width", 0),
        "solder_mask_bridge": c.get("solder_mask_bridge", 0),
        "types": dict(c),
    }


def main() -> None:
    text = PCB.read_text()
    (WORK / "before_fix.kicad_pcb").write_text(text)
    text = fix_shorts(text)
    text = stitch_gnd_conservative(text, max_add=60)
    PCB.write_text(text)
    print("running DRC...")
    drc = run_drc(PCB, WORK / "drc_after_shorts.json")
    s = summarize(drc)
    print(json.dumps(s, indent=2))
    for i, sh in enumerate([x for x in drc.get("violations", []) if x.get("type") == "shorting_items"]):
        print(f"SHORT {i+1}: {sh.get('description')}")
        for it in sh.get("items", []):
            print("  ", it.get("description"), it.get("pos"))
    (WORK / "summary.json").write_text(json.dumps(s, indent=2))


if __name__ == "__main__":
    main()
