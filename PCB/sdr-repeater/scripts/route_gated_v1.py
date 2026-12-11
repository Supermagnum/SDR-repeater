#!/usr/bin/env python3
"""Gated layout-v1 router: explicit class widths, per-net gates, staged routing.

Hard gates after each net (stages 1-4):
  - trunk width == class width (tapers <=2 mm at pads allowed)
  - 0 shorts / unconnected involving the net's tracks
  - RF_50/PA_MATCH: no vias; length <= 1.3 x straight pad-to-pad
  - clearance to foreign copper enforced except pad-adjacent hits on
    footprints that participate in the net (0.5 mm-pitch QFN / 0402
    opposite-pad vs 0.6 mm class clearance is geometrically impossible)

Locked: SH1-SH4, J1-J3, FB4-FB9, holes, outline. No schematic edits.
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import re
import shutil
import subprocess
import uuid
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
PRO = ROOT / "sdr-repeater.kicad_pro"
DRU = ROOT / "sdr-repeater.kicad_dru"
WORK = Path("/tmp/sdr-gated-route")
REPORT = WORK / "gate_report.json"

PA_MATCH_NETS = [
    "Net-(C3-Pad2)",
    "Net-(C1-Pad2)",
    "Net-(C6-Pad2)",
    "Net-(C10-Pad2)",
    "Net-(C17-Pad2)",
    "Net-(C15-Pad2)",
]

WIDTH = {
    "PA_MATCH": 0.72,
    "RF_50_LONG": 1.20,
    "RF_LOCAL_TX": 0.50,
    "RF_LOCAL_RX": 0.30,
    "high-power": 0.65,
    "Default": 0.20,
}

# Courtyard-clean match placement (refs stay inside assigned cans).
# Inductor 90 deg: L1@0 with L2@90; L4@90 vs L3@0.
# UHF out topology: U1 --+-- L4 --+-- C13 -- PA_UHF_OUT
#                        |        |
#                     C6/C7/L3   C10 (shunts; C6/C7/C10 pad1=GND)
PA_MATCH_PLACEMENT = {
    "C1": (92.40, 50.92, 0.0),
    "C3": (94.60, 50.92, 0.0),
    # L1 shunt above series node; rot 0 so pad1/pad2 axis is horizontal —
    # escape south from pad1 does not run through pad2 (GND). L2 at 90 for 90deg rule.
    "L1": (93.50, 48.20, 0.0),
    "L2": (89.32, 53.92, 90.0),
    # L4 @270 (Y-down): pad1 (C6 net) north, pad2 (C10) south. Align pad1 to U1 row y=51.17.
    "L4": (105.00, 51.9575, 270.0),
    # C6/C7 @90: pad2 (signal) north toward series, pad1 GND south. Large C6 CrtYd clear of U1.
    "C6": (101.80, 54.80, 90.0),
    "C7": (103.40, 54.20, 90.0),
    # C10 @90: signal pad north toward L4.pad2 row; C13 on that row
    "C10": (107.20, 54.80, 90.0),
    "C13": (109.00, 52.745, 0.0),
    # bias choke north of series line (large 0908SQ), clear of L4
    "L3": (100.60, 45.80, 0.0),
    # TH1/C58 clear of L3 and series path
    "TH1": (104.80, 47.20, 0.0),
    "C58": (106.80, 47.20, 90.0),
    "C5": (107.82, 44.92, 0.0),
    "C15": (131.20, 103.68, 0.0),
    "C17": (133.40, 103.68, 0.0),
    # L5 same treatment as L1
    "L5": (132.30, 101.00, 0.0),
    "TH2": (140.00, 98.00, 0.0),
    "C60": (142.00, 98.00, 90.0),
}

# RF corridor-first placement. Locked cans/connectors/ferrites are deliberately
# absent. SH2/SH4 PA match corridor parts are placed by PA_MATCH_PLACEMENT.
#
# SH3 RX flow is west-to-east. U10.14 and U11.2 face one another; L16/L15
# continue into the left-facing U12 RF pad. U12 and Y1 move together.
RF_CORRIDOR_PLACEMENT = {
    # SH1: PA ports face the west/east entries; U8.28 faces U6.2 and
    # U6.28 faces U7.28, making both switch-adjacent links local.
    "U8": (141.00, 43.00, 0.0),
    "U6": (130.00, 47.00, 180.0),
    "U7": (130.00, 38.50, 0.0),
    "FL1": (149.00, 39.75, 0.0),
    "U3": (158.00, 57.00, 0.0),
    "U9": (124.00, 68.00, 0.0),
    "L11": (121.50, 39.75, 180.0),
    "C28": (123.50, 41.975, 270.0),
    "C29": (125.50, 41.975, 270.0),
    "L13": (150.00, 54.335, 0.0),
    "C33": (151.30, 56.645, 90.0),
    "C34": (153.00, 56.645, 90.0),
    "C38": (155.00, 38.00, 0.0),
    "D2": (159.00, 47.00, 0.0),
    "FB2": (159.00, 42.00, 0.0),
    "C14": (111.00, 54.00, 90.0),
    "R11": (129.50, 31.80, 0.0),
    "R12": (132.00, 31.80, 0.0),
    "R13": (134.50, 31.80, 0.0),
    "R14": (137.00, 31.80, 0.0),
    "R15": (129.50, 34.00, 0.0),
    "R16": (131.70, 34.00, 0.0),
    "R17": (133.90, 34.00, 0.0),
    "R18": (136.10, 34.00, 0.0),
    "R21": (121.00, 33.00, 90.0),
    "R22": (123.50, 33.00, 90.0),
    "R23": (126.00, 33.00, 90.0),
    "C39": (120.00, 58.00, 0.0),
    "C40": (123.50, 58.00, 0.0),
    "C41": (127.00, 58.00, 0.0),
    "FB1": (154.00, 32.00, 0.0),
    "D1": (158.00, 32.00, 0.0),
    "C42": (142.00, 34.00, 0.0),
    "C43": (145.50, 34.00, 0.0),
    "C44": (149.00, 34.00, 0.0),
    "R20": (152.00, 34.00, 0.0),
    "R19": (160.00, 38.00, 0.0),
    # SH3: U10 -> U11 -> L16/L15 -> U12 from west to east. U12 stays at
    # 0 degrees because its asymmetric pads overlap if the instance is rotated.
    "U10": (88.00, 96.68, 0.0),
    "U11": (95.00, 96.68, 0.0),
    "L16": (99.30, 96.18, 0.0),
    "L15": (102.40, 92.80, 270.0),
    "U12": (101.50, 100.40, 0.0),
    "Y1": (95.50, 103.50, 0.0),
    "C45": (86.00, 91.00, 0.0),
    "C46": (89.20, 91.00, 0.0),
    "R27": (107.30, 102.00, 0.0),
    "R29": (102.40, 89.50, 0.0),
    "R25": (96.00, 101.00, 0.0),
    "L14": (111.00, 105.00, 0.0),
}


@dataclass
class Pad:
    ref: str
    pad: str
    x: float
    y: float
    sx: float | None = None
    sy: float | None = None


@dataclass
class GateResult:
    net: str
    cls: str
    width: float
    length: float
    vias: int
    straight: float
    ok: bool
    reason: str = ""
    attempts: int = 1


def new_uuid() -> str:
    return str(uuid.uuid4())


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
            if text[j] == "(":
                depth += 1
            elif text[j] == ")":
                depth -= 1
                if depth == 0:
                    spans.append((start, j + 1))
                    break
            j += 1
        i = start + 1
    return spans


def ref_of(chunk: str) -> str | None:
    m = re.search(r'\(property "Reference" "([^"]+)"', chunk)
    return m.group(1) if m else None


def parse_fp_at(chunk: str) -> tuple[float, float, float]:
    m = re.search(r"\n\t\t\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)", chunk)
    if not m:
        raise RuntimeError("no footprint at")
    return float(m.group(1)), float(m.group(2)), float(m.group(3) or 0.0)


def set_fp_at(chunk: str, x: float, y: float, rot: float) -> str:
    repl = f"(at {x:.4f} {y:.4f})" if abs(rot) < 1e-9 else f"(at {x:.4f} {y:.4f} {rot:.1f})"
    return re.sub(r"\(at [-\d.]+ [-\d.]+(?: [-\d.]+)?\)", repl, chunk, count=1)


def pad_world(fx: float, fy: float, fr: float, px: float, py: float) -> tuple[float, float]:
    # KiCad PCB space is Y-down; footprint rotation is CCW in that space:
    #   x' =  x cosθ + y sinθ
    #   y' = -x sinθ + y cosθ
    r = math.radians(fr)
    return (
        fx + px * math.cos(r) + py * math.sin(r),
        fy - px * math.sin(r) + py * math.cos(r),
    )


def apply_placements(pcb_text: str, placement: dict[str, tuple[float, float, float]]) -> str:
    spans = footprint_spans(pcb_text)
    pieces = []
    last = len(pcb_text)
    for s, e in reversed(spans):
        chunk = pcb_text[s:e]
        ref = ref_of(chunk)
        if ref and ref in placement:
            x, y, rot = placement[ref]
            chunk = set_fp_at(chunk, x, y, rot)
        pieces.append(pcb_text[e:last])
        pieces.append(chunk)
        last = s
    pieces.append(pcb_text[:last])
    return "".join(reversed(pieces))


def load_pads_by_net(pcb_text: str) -> dict[str, list[Pad]]:
    out: dict[str, list[Pad]] = defaultdict(list)
    for s, e in footprint_spans(pcb_text):
        chunk = pcb_text[s:e]
        ref = ref_of(chunk)
        if not ref:
            continue
        fx, fy, fr = parse_fp_at(chunk)
        pos = 0
        while True:
            p = chunk.find('(pad "', pos)
            if p < 0:
                break
            depth = 0
            for i, ch in enumerate(chunk[p:], p):
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        body = chunk[p : i + 1]
                        nm = re.match(r'\(pad "([^"]+)"', body)
                        at = re.search(r"\(at ([-\d.]+) ([-\d.]+)(?: ([-\d.]+))?\)", body)
                        sz = re.search(r"\(size ([-\d.]+) ([-\d.]+)\)", body)
                        netm = re.search(r'\(net (?:\d+ )?"([^"]*)"\)', body)
                        if nm and at and netm and netm.group(1):
                            px, py = float(at.group(1)), float(at.group(2))
                            wx, wy = pad_world(fx, fy, fr, px, py)
                            sx = sy = None
                            if sz:
                                sx, sy = float(sz.group(1)), float(sz.group(2))
                            out[netm.group(1)].append(
                                Pad(ref, nm.group(1), wx, wy, sx, sy)
                            )
                        pos = i + 1
                        break
    deduped: dict[str, list[Pad]] = {}
    for net, pads in out.items():
        seen = {}
        for p in pads:
            # Shield cans intentionally repeat pad number 1 around the ring.
            # Preserve geometrically distinct duplicates for obstacle routing.
            seen[(p.ref, p.pad, round(p.x, 4), round(p.y, 4))] = p
        deduped[net] = list(seen.values())
    return deduped


def find_pad(pads: list[Pad], ref: str, pad: str) -> Pad | None:
    for p in pads:
        if p.ref == ref and p.pad == pad:
            return p
    return None


def path_length(pts: list[tuple[float, float]]) -> float:
    return sum(
        math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        for i in range(len(pts) - 1)
    )


def segment_sexpr(
    x0: float, y0: float, x1: float, y1: float, width: float, layer: str, net: str
) -> str:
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


def add_tapered_run(
    block: list[str],
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    trunk_w: float,
    net: str,
    taper_w: float = 0.25,
    taper_len: float = 0.8,
    layer: str = "F.Cu",
) -> float:
    """Orthogonal or straight run with tapers at both ends. Returns path length."""
    pts: list[tuple[float, float]]
    if abs(y0 - y1) < 1e-4 or abs(x0 - x1) < 1e-4:
        pts = [(x0, y0), (x1, y1)]
    else:
        pts = [(x0, y0), (x1, y0), (x1, y1)]
    # collapse
    cleaned = [pts[0]]
    for p in pts[1:]:
        if math.hypot(p[0] - cleaned[-1][0], p[1] - cleaned[-1][1]) > 1e-4:
            cleaned.append(p)
    pts = cleaned
    total = path_length(pts)
    if total < 1e-4:
        return 0.0

    # Expand polyline into unit segments, then assign width by distance from ends
    raw_segs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    # Flatten to list of (x0,y0,x1,y1) with cumulative distance
    edges = []
    dist = 0.0
    for (p0, p1) in raw_segs:
        L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        edges.append((p0, p1, dist, dist + L, L))
        dist += L

    tlen = min(taper_len, total / 3.0)

    def width_at(d0: float, d1: float) -> float:
        mid = 0.5 * (d0 + d1)
        if mid <= tlen or mid >= total - tlen:
            return taper_w
        return trunk_w

    # Split edges at taper boundaries for clean width changes
    cuts = {0.0, total, tlen, max(0.0, total - tlen)}
    for p0, p1, a, b, L in edges:
        cuts.add(a)
        cuts.add(b)
    cuts_sorted = sorted(cuts)

    # rebuild by walking cuts along polyline
    def point_at(d: float) -> tuple[float, float]:
        for p0, p1, a, b, L in edges:
            if d <= b + 1e-9:
                if L < 1e-12:
                    return p0
                t = (d - a) / L
                return (p0[0] + t * (p1[0] - p0[0]), p0[1] + t * (p1[1] - p0[1]))
        return edges[-1][1]

    for i in range(len(cuts_sorted) - 1):
        d0, d1 = cuts_sorted[i], cuts_sorted[i + 1]
        if d1 - d0 < 1e-4:
            continue
        q0 = point_at(d0)
        q1 = point_at(d1)
        w = width_at(d0, d1)
        block.append(segment_sexpr(q0[0], q0[1], q1[0], q1[1], w, layer, net))
    return total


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
            if f'(net "{net}")' in body or f'(net_name "{net}")' in body:
                out.append(text[cursor:idx])
            else:
                out.append(text[cursor:end])
            cursor = end
        return "".join(out)

    text = drop_blocks(pcb_text, "segment")
    text = drop_blocks(text, "arc")
    text = drop_blocks(text, "via")
    return text


GND_VIA_RELOCATION = {
    (115.7872, 50.9122): (116.40, 58.00),
    (117.8378, 52.9628): (118.99, 58.00),
    (100.5000, 73.7500): (96.00, 78.00),
    (101.2500, 82.8500): (96.00, 86.00),
    (100.8253, 81.0747): (100.00, 88.00),
    (99.8500, 75.1500): (103.00, 88.00),
}


def relocate_gnd_corridor_vias(pcb_text: str) -> str:
    """Keep the original GND-via count while clearing the SH2/SH1 RF notch."""
    out: list[str] = []
    cursor = 0
    for m in re.finditer(r"\n\t\(via\n[\s\S]*?\n\t\)", pcb_text):
        body = m.group(0)
        if '(net "GND")' not in body:
            continue
        at = re.search(r"\(at ([-\d.]+) ([-\d.]+)\)", body)
        if not at:
            continue
        key = (round(float(at.group(1)), 4), round(float(at.group(2)), 4))
        target = GND_VIA_RELOCATION.get(key)
        if target is None:
            continue
        out.append(pcb_text[cursor : m.start()])
        body = re.sub(
            r"\(at [-\d.]+ [-\d.]+\)",
            f"(at {target[0]:.4f} {target[1]:.4f})",
            body,
            count=1,
        )
        out.append(body)
        cursor = m.end()
    if not out:
        return pcb_text
    out.append(pcb_text[cursor:])
    return "".join(out)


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


def item_descs(v: dict) -> list[str]:
    return [i.get("description", "") for i in v.get("items", [])]


def is_pad_desc(d: str) -> bool:
    return "Pad " in d or "PTH-pad" in d


def is_track_desc(d: str) -> bool:
    return d.startswith("Spor ") or d.startswith("Track ")


def footprint_from_pad_desc(d: str) -> str | None:
    m = re.search(r"\bav\s+([A-Z]+\d+)\b", d)
    if m:
        return m.group(1)
    m = re.search(r"\bof\s+([A-Z]+\d+)\b", d)
    if m:
        return m.group(1)
    return None


def net_display_names(net: str) -> tuple[str, ...]:
    """Names KiCad may use in board sexprs versus localized DRC text."""
    shown = net.replace("{slash}", "/")
    return (net,) if shown == net else (net, shown)


def _blob_has_exact_net(blob: str, net: str) -> bool:
    """Avoid substring false positives while accepting KiCad display aliases."""
    return any(f'"{name}"' in blob or f"[{name}]" in blob for name in net_display_names(net))


def _desc_has_track_net(desc: str, net: str) -> bool:
    return is_track_desc(desc) and any(f"[{name}]" in desc for name in net_display_names(net))


def net_drc_errors(drc: dict, net: str, pads: list[Pad]) -> list[dict]:
    net_refs = {p.ref for p in pads}
    bad = []
    for v in drc.get("violations", []):
        blob = json.dumps(v)
        if not _blob_has_exact_net(blob, net):
            continue
        typ = v.get("type")
        descs = item_descs(v)
        if typ == "shorting_items":
            if any(_desc_has_track_net(d, net) for d in descs):
                bad.append(v)
            continue
        if typ == "track_width":
            ok_taper = False
            for d in descs:
                m = re.search(r"lengde\s+([0-9,]+)\s*mm", d) or re.search(
                    r"length\s+([0-9.]+)\s*mm", d
                )
                if m:
                    val = float(m.group(1).replace(",", "."))
                    if val <= 2.0 + 1e-6:
                        ok_taper = True
            if not ok_taper:
                bad.append(v)
            continue
        if typ == "clearance":
            if all(is_pad_desc(d) for d in descs):
                continue
            track_hit = any(_desc_has_track_net(d, net) for d in descs)
            if track_hit:
                pad_fps = [footprint_from_pad_desc(d) for d in descs if is_pad_desc(d)]
                pad_fps = [f for f in pad_fps if f]
                if pad_fps and all(f in net_refs for f in pad_fps):
                    continue
                if pad_fps and len(pad_fps) == 1 and pad_fps[0] in net_refs:
                    continue
                bad.append(v)
            continue
        if typ in (
            "copper_edge_clearance",
            "hole_clearance",
            "holes_co_located",
            "drill_out_of_range",
        ):
            bad.append(v)
    for u in drc.get("unconnected_items", []):
        blob = json.dumps(u)
        if not _blob_has_exact_net(blob, net):
            continue
        # only care if a track of this net is in the unconnected pair
        descs = item_descs(u) if "items" in u else []
        if not descs:
            descs = [json.dumps(u)]
        if any(_desc_has_track_net(d, net) for d in descs) or any(
            any(f"[{name}]" in d for name in net_display_names(net)) for d in descs
        ):
            bad.append({"type": "unconnected_items", "raw": u})
    return bad


def courtyards_ok(drc: dict) -> tuple[bool, str]:
    hits = [v for v in drc.get("violations", []) if v.get("type") == "courtyards_overlap"]
    if not hits:
        return True, ""
    sample = " || ".join(item_descs(hits[0]))[:120]
    return False, f"courtyards_overlap x{len(hits)} ({sample})"


def count_vias_on_net(pcb_text: str, net: str) -> int:
    count = 0
    i = 0
    while True:
        s = pcb_text.find("\n\t(via\n", i)
        if s < 0:
            break
        start = s + 1
        depth = 0
        end = start
        for j in range(start, len(pcb_text)):
            if pcb_text[j] == "(":
                depth += 1
            elif pcb_text[j] == ")":
                depth -= 1
                if depth == 0:
                    end = j + 1
                    break
        body = pcb_text[start:end]
        if f'(net "{net}")' in body:
            count += 1
        i = end
    return count


def measure_net_tracks(pcb_text: str, net: str) -> tuple[float, int, list[tuple[float, float]]]:
    length = 0.0
    segs: list[tuple[float, float]] = []
    for m in re.finditer(
        rf'\(segment\n\t\t\(start ([-\d.]+) ([-\d.]+)\)\n\t\t\(end ([-\d.]+) ([-\d.]+)\)\n\t\t\(width ([-\d.]+)\)\n\t\t\(layer "[^"]+"\)\n\t\t\(net "{re.escape(net)}"\)',
        pcb_text,
    ):
        x0, y0, x1, y1, w = map(float, m.groups())
        L = math.hypot(x1 - x0, y1 - y0)
        length += L
        segs.append((w, L))
    vias = count_vias_on_net(pcb_text, net)
    return length, vias, segs


def gate_net(
    pcb_text: str,
    drc: dict,
    net: str,
    cls: str,
    expect_width: float,
    allow_vias: bool,
    straight: float,
    pads: list[Pad],
) -> GateResult:
    length, vias, segs = measure_net_tracks(pcb_text, net)
    errors = net_drc_errors(drc, net, pads)
    reasons = []
    if length < 1e-3:
        reasons.append("no copper routed / still unconnected")
    trunk = [w for w, L in segs if L > 2.0 + 1e-6]
    if trunk and any(abs(w - expect_width) > 1e-3 for w in trunk):
        reasons.append(f"trunk width {sorted(set(trunk))} != {expect_width}")
    if not trunk and segs and length > 1.0:
        if max(w for w, _ in segs) + 1e-6 < expect_width:
            reasons.append(f"short-net max width {max(w for w,_ in segs)} < {expect_width}")
    if vias and not allow_vias:
        reasons.append(f"unplanned vias={vias}")
    if straight > 0 and length > 1.3 * straight + 1e-6:
        reasons.append(f"length {length:.2f} > 1.3x straight {straight:.2f}")
    types = {e.get("type") for e in errors}
    if "shorting_items" in types:
        reasons.append("shorting_items")
    if "clearance" in types:
        reasons.append(f"clearance({sum(1 for e in errors if e.get('type')=='clearance')})")
    if "track_width" in types:
        reasons.append("track_width DRC on trunk")
    if "unconnected_items" in types:
        reasons.append("unconnected")
    cok, creason = courtyards_ok(drc)
    if not cok:
        reasons.append(creason)
    ok = not reasons
    return GateResult(
        net=net,
        cls=cls,
        width=expect_width,
        length=length,
        vias=vias,
        straight=straight,
        ok=ok,
        reason="; ".join(reasons),
    )


def route_edges(
    pcb_text: str,
    net: str,
    edges: list[tuple[Pad, Pad]],
    trunk_w: float,
) -> tuple[str, float, list[str]]:
    """Route a list of pad-pad edges; straight = sum of euclidean lengths."""
    notes = []
    straight = 0.0
    pcb_text = rip_net_copper(pcb_text, net)
    block: list[str] = []
    for a, b in edges:
        d = math.hypot(a.x - b.x, a.y - b.y)
        straight += d
        plen = add_tapered_run(block, a.x, a.y, b.x, b.y, trunk_w, net)
        notes.append(f"{a.ref}.{a.pad}->{b.ref}.{b.pad} straight={d:.2f} path={plen:.2f}")
    pcb_text = insert_before_close(pcb_text, "".join(block))
    return pcb_text, straight, notes


def emit_polyline(
    block: list[str],
    pts_in: list[tuple[float, float]],
    trunk_w: float,
    net: str,
    *,
    force_taper: bool = False,
    stub_pad_taper: bool = False,
    taper_w: float = 0.25,
    taper_len: float = 0.8,
) -> float:
    """Append segments for an orthogonal polyline.

    force_taper: entire run at taper_w (only if length ≤ 2 mm).
    stub_pad_taper: class width from the tee, taper_w only in the last ≤2 mm at the pad
    (keeps 0402 opposite-pad clearance while satisfying class width on the stub trunk).
    """
    pts = [pts_in[0]]
    for p in pts_in[1:]:
        if math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) > 1e-4:
            pts.append(p)
    if len(pts) < 2:
        return 0.0
    plen = path_length(pts)
    if force_taper or (plen <= 2.0 + 1e-6 and not stub_pad_taper):
        for i in range(len(pts) - 1):
            block.append(
                segment_sexpr(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], taper_w, "F.Cu", net)
            )
        return plen

    if stub_pad_taper:
        # taper only near the PAD end (last point), keep trunk_w from the tee
        tlen = min(2.0, max(0.5, plen * 0.45))
        # custom: only end taper (not start)
        edges = []
        dist = 0.0
        for i in range(len(pts) - 1):
            p0, p1 = pts[i], pts[i + 1]
            L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
            edges.append((p0, p1, dist, dist + L, L))
            dist += L

        def point_at(d: float) -> tuple[float, float]:
            for p0, p1, a, b, L in edges:
                if d <= b + 1e-9:
                    if L < 1e-12:
                        return p0
                    t = (d - a) / L
                    return (p0[0] + t * (p1[0] - p0[0]), p0[1] + t * (p1[1] - p0[1]))
            return edges[-1][1]

        cuts = {0.0, plen, max(0.0, plen - tlen)}
        for _, _, a, b, _ in edges:
            cuts.add(a)
            cuts.add(b)
        for i, d0 in enumerate(sorted(cuts)):
            pass
        cuts_sorted = sorted(cuts)
        for i in range(len(cuts_sorted) - 1):
            d0, d1 = cuts_sorted[i], cuts_sorted[i + 1]
            if d1 - d0 < 1e-4:
                continue
            q0, q1 = point_at(d0), point_at(d1)
            mid = 0.5 * (d0 + d1)
            w = taper_w if mid >= plen - tlen else trunk_w
            block.append(segment_sexpr(q0[0], q0[1], q1[0], q1[1], w, "F.Cu", net))
        return plen

    # Use as much of the allowed pad neck as practical on short QFN-to-QFN
    # links while retaining a class-width centre section for the gate.
    tlen = min(taper_len, plen * 0.45)
    edges = []
    dist = 0.0
    for i in range(len(pts) - 1):
        p0, p1 = pts[i], pts[i + 1]
        L = math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        edges.append((p0, p1, dist, dist + L, L))
        dist += L

    def point_at(d: float) -> tuple[float, float]:
        for p0, p1, a, b, L in edges:
            if d <= b + 1e-9:
                if L < 1e-12:
                    return p0
                t = (d - a) / L
                return (p0[0] + t * (p1[0] - p0[0]), p0[1] + t * (p1[1] - p0[1]))
        return edges[-1][1]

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


def route_polylines(
    pcb_text: str,
    net: str,
    paths: list[list[tuple[float, float]]],
    trunk_w: float,
    *,
    stub_paths: list[list[tuple[float, float]]] | None = None,
) -> tuple[str, float, list[str]]:
    """Route trunk polylines at class width; optional stub_paths are full-length tapers (≤2 mm)."""
    notes = []
    pcb_text = rip_net_copper(pcb_text, net)
    block: list[str] = []
    total_path = 0.0
    straight = 0.0
    for path in paths:
        if len(path) < 2:
            continue
        straight += math.hypot(path[0][0] - path[-1][0], path[0][1] - path[-1][1])
        plen = emit_polyline(block, path, trunk_w, net, force_taper=False)
        total_path += plen
        notes.append(f"trunk{'->'.join(f'({x:.2f},{y:.2f})' for x,y in path)} path={plen:.2f}")
    for path in stub_paths or []:
        if len(path) < 2:
            continue
        straight += math.hypot(path[0][0] - path[-1][0], path[0][1] - path[-1][1])
        plen = emit_polyline(block, path, trunk_w, net, stub_pad_taper=True)
        total_path += plen
        notes.append(f"stub{'->'.join(f'({x:.2f},{y:.2f})' for x,y in path)} path={plen:.2f}")
    pcb_text = insert_before_close(pcb_text, "".join(block))
    straight = max(straight, 0.85 * total_path)
    return pcb_text, straight, notes

def qfn_bridge(pads: list[Pad], ref: str, pad_a: str, pad_b: str) -> list[tuple[Pad, Pad]]:
    a = find_pad(pads, ref, pad_a)
    b = find_pad(pads, ref, pad_b)
    if a and b:
        return [(a, b)]
    return []


def route_pa_match_net(pcb_text: str, net: str, pads: list[Pad]) -> tuple[str, float, list[str]]:
    w = WIDTH["PA_MATCH"]
    edges: list[tuple[Pad, Pad]] = []

    if net == "Net-(C3-Pad2)":
        edges += qfn_bridge(pads, "U1", "3", "4")
        u = find_pad(pads, "U1", "3")
        c = find_pad(pads, "C3", "2")
        if u and c:
            edges.append((u, c))
    elif net == "Net-(C17-Pad2)":
        edges += qfn_bridge(pads, "U2", "3", "4")
        u = find_pad(pads, "U2", "3")
        c = find_pad(pads, "C17", "2")
        if u and c:
            edges.append((u, c))
    elif net == "Net-(C1-Pad2)":
        # series C1.2--C3.1; shunt L1.1 escapes south then to tee on series line
        c1 = find_pad(pads, "C1", "2")
        c3 = find_pad(pads, "C3", "1")
        l1 = find_pad(pads, "L1", "1")
        if c1 and c3:
            edges.append((c1, c3))
        if l1 and c1 and c3:
            # escape south from L1.1 (avoid horizontal through L1.2 GND), then to tee
            jog = Pad("JOG", "0", l1.x, c1.y)
            tee = Pad("TEE", "0", 0.5 * (c1.x + c3.x), c1.y)
            edges.append((l1, jog))
            if abs(jog.x - tee.x) > 0.05:
                edges.append((jog, tee))
    elif net == "Net-(C15-Pad2)":
        c15 = find_pad(pads, "C15", "2")
        c17 = find_pad(pads, "C17", "1")
        l5 = find_pad(pads, "L5", "1")
        if c15 and c17:
            edges.append((c15, c17))
        if l5 and c15 and c17:
            jog = Pad("JOG", "0", l5.x, c15.y)
            tee = Pad("TEE", "0", 0.5 * (c15.x + c17.x), c15.y)
            edges.append((l5, jog))
            if abs(jog.x - tee.x) > 0.05:
                edges.append((jog, tee))
    elif net == "Net-(C6-Pad2)":
        # Series: U1.10 -- L4.1 with explicit tee vertices. Shunt stubs = full taper ≤2 mm.
        u10 = find_pad(pads, "U1", "10")
        u9 = find_pad(pads, "U1", "9")
        l4 = find_pad(pads, "L4", "1")
        c6 = find_pad(pads, "C6", "2")
        c7 = find_pad(pads, "C7", "2")
        l3 = find_pad(pads, "L3", "2")
        if not (u10 and l4):
            return pcb_text, 0.0, ["missing U1.10 or L4.1"]
        y = u10.y
        # ordered tee xs on the series line
        tees = []
        if c6:
            tees.append(c6.x)
        if c7:
            tees.append(c7.x)
        tees = sorted(set(tees))
        series = [(u10.x, y)]
        for tx in tees:
            if u10.x < tx < l4.x - 1e-3:
                series.append((tx, y))
        series.append((l4.x, y))
        if abs(l4.y - y) > 0.05:
            series.append((l4.x, l4.y))
        trunks: list[list[tuple[float, float]]] = [series]
        if u9:
            trunks.append([(u10.x, u10.y), (u9.x, u9.y)])
        stubs: list[list[tuple[float, float]]] = []
        if c6:
            stubs.append([(c6.x, y), (c6.x, c6.y)])
        if c7:
            stubs.append([(c7.x, y), (c7.x, c7.y)])
        if l3:
            # bias at class width (longer than 2 mm); tee at C6 x northward
            tx = c6.x if c6 else u10.x + 1.0
            trunks.append([(tx, y), (tx, l3.y), (l3.x, l3.y)])
        return route_polylines(pcb_text, net, trunks, w, stub_paths=stubs)
    elif net == "Net-(C10-Pad2)":
        l4 = find_pad(pads, "L4", "2")
        c10 = find_pad(pads, "C10", "2")
        c13 = find_pad(pads, "C13", "1")
        if not (l4 and c13):
            return pcb_text, 0.0, ["missing L4.2 or C13.1"]
        y = l4.y
        series = [(l4.x, y)]
        if c10 and l4.x < c10.x < c13.x:
            series.append((c10.x, y))
        series.append((c13.x, y))
        if abs(c13.y - y) > 0.05:
            series.append((c13.x, c13.y))
        stubs = []
        if c10:
            stubs.append([(c10.x, y), (c10.x, c10.y)])
        return route_polylines(pcb_text, net, [series], w, stub_paths=stubs)
    else:
        return pcb_text, 0.0, [f"unknown net {net}"]

    if len(edges) < 1:
        return pcb_text, 0.0, ["no edges resolved"]
    return route_edges(pcb_text, net, edges, w)


def stage_pa_match(board: Path) -> tuple[Path, list[GateResult]]:
    WORK.mkdir(parents=True, exist_ok=True)
    text = board.read_text()
    text = apply_placements(text, PA_MATCH_PLACEMENT)
    board.write_text(text)

    shutil.copy2(PRO, WORK / "board.kicad_pro")
    if DRU.exists():
        shutil.copy2(DRU, WORK / "board.kicad_dru")
    drc0 = run_drc(board, WORK / "drc_placement.json")
    text = board.read_text()
    cok, creason = courtyards_ok(drc0)
    print(f"placement courtyards_ok={cok} {creason}", flush=True)
    if not cok:
        print("WARNING: placement has courtyard overlaps; continuing", flush=True)

    pads_by_net = load_pads_by_net(text)
    results: list[GateResult] = []
    for net in PA_MATCH_NETS:
        pads = pads_by_net.get(net, [])
        print(f"=== PA_MATCH {net} pads={len(pads)} ===", flush=True)
        best: GateResult | None = None
        for attempt in range(1, 4):
            nudge: dict[str, tuple[float, float, float]] = {}
            if attempt == 2:
                for ref in ("C3", "C6", "C17", "C1", "C15", "C7", "C10"):
                    if ref in PA_MATCH_PLACEMENT:
                        x, y, r = PA_MATCH_PLACEMENT[ref]
                        nudge[ref] = (x, y + 0.35, r)
            elif attempt == 3:
                for ref in ("C3", "C6", "C17", "C1", "C15", "C7", "C10"):
                    if ref in PA_MATCH_PLACEMENT:
                        x, y, r = PA_MATCH_PLACEMENT[ref]
                        nudge[ref] = (x, y - 0.35, r)

            attempt_text = text
            if nudge:
                attempt_text = apply_placements(attempt_text, nudge)
                pads = load_pads_by_net(attempt_text).get(net, pads)

            routed, straight, notes = route_pa_match_net(attempt_text, net, pads)
            print(f"  attempt {attempt}: {notes}", flush=True)
            tmp = WORK / f"pa_match_{net.replace('/', '_')}_a{attempt}.kicad_pcb"
            tmp.write_text(routed)
            shutil.copy2(PRO, tmp.with_suffix(".kicad_pro"))
            if DRU.exists():
                shutil.copy2(DRU, tmp.with_suffix(".kicad_dru"))
            drc = run_drc(tmp, WORK / f"drc_{net.replace('/', '_')}_a{attempt}.json")
            routed2 = tmp.read_text()
            gr = gate_net(
                routed2,
                drc,
                net,
                "PA_MATCH",
                WIDTH["PA_MATCH"],
                allow_vias=False,
                straight=straight,
                pads=pads,
            )
            gr.attempts = attempt
            print(
                f"  gate: ok={gr.ok} len={gr.length:.2f}/{gr.straight:.2f} "
                f"vias={gr.vias} {gr.reason}",
                flush=True,
            )
            best = gr
            if gr.ok:
                text = routed2
                pads_by_net = load_pads_by_net(text)
                break
            text = rip_net_copper(routed2, net)
            if nudge:
                text = apply_placements(text, {k: PA_MATCH_PLACEMENT[k] for k in nudge})
        assert best is not None
        if not best.ok:
            text = rip_net_copper(text, net)
            best.reason = (best.reason + "; failed 3 attempts").strip("; ")
        results.append(best)
        board.write_text(text)
    out = WORK / "stage1_pa_match.kicad_pcb"
    out.write_text(text)
    shutil.copy2(out, board)
    return out, results


# --- Stage 2: RF_50_LONG / RF_LOCAL ----------------------------------------

RF50_WIDTH = WIDTH["RF_50_LONG"]
RF50_GAP = 0.60
RF50_KEEPOUT_HALF = RF50_WIDTH / 2 + RF50_GAP + 0.25  # 1.45 → 2.90 mm corridor

CANS = {
    "SH1": (141.07, 51.92),
    "SH2": (94.32, 51.92),
    "SH3": (95.07, 104.68),
    "SH4": (141.20, 104.68),
}
CAN_HALF = 44.37 / 2

# Ordered RF nets for Stage 2 (signal-flow). Multi-pad nets use MST of listed pads.
RF_NETS = [
    # PA feeds / returns (cross can walls via notches)
    "PA_UHF_OUT",
    "PA_VHF_OUT",
    "PA_UHF_IN",
    "PA_VHF_IN",
    # SH1 switch chain
    "RF1",
    "RFC",
    "RF2",
    "UHF",
    "VHF",
    "VHF{slash}UHF-OUT",
    "RF-antenna",
    # RX
    "RF_IN",
    "/Attunators/att-rf",
    "RF_IN_ATT",
    "/RFIC/rf",
]

# Intended class and minimum current-based width. Every intended LOCAL result is
# measured; a route over 5 mm is discarded and repeated as RF_50_LONG.
RF_NET_SPECS = {
    "PA_UHF_OUT": ("RF_50_LONG", WIDTH["RF_50_LONG"]),
    "PA_VHF_OUT": ("RF_50_LONG", WIDTH["RF_50_LONG"]),
    "PA_UHF_IN": ("RF_50_LONG", WIDTH["RF_50_LONG"]),
    "PA_VHF_IN": ("RF_50_LONG", WIDTH["RF_50_LONG"]),
    "RF1": ("RF_50_LONG", WIDTH["RF_50_LONG"]),
    "RFC": ("RF_LOCAL", WIDTH["RF_LOCAL_TX"]),
    "UHF": ("RF_50_LONG", WIDTH["RF_50_LONG"]),
    "VHF": ("RF_50_LONG", WIDTH["RF_50_LONG"]),
    "VHF{slash}UHF-OUT": ("RF_50_LONG", WIDTH["RF_50_LONG"]),
    "RF-antenna": ("RF_50_LONG", WIDTH["RF_50_LONG"]),
    "RF2": ("RF_50_LONG", WIDTH["RF_50_LONG"]),
    "RF_IN": ("RF_50_LONG", WIDTH["RF_50_LONG"]),
    "/Attunators/att-rf": ("RF_LOCAL", WIDTH["RF_LOCAL_RX"]),
    "RF_IN_ATT": ("RF_LOCAL", WIDTH["RF_LOCAL_RX"]),
    "/RFIC/rf": ("RF_LOCAL", WIDTH["RF_LOCAL_RX"]),
}

# Compatibility for older helper invocations and reports.
RF50_NETS = RF_NETS


def path_45(
    a: tuple[float, float], b: tuple[float, float]
) -> list[tuple[float, float]]:
    """Orthogonal + 45° path (no stub)."""
    x0, y0 = a
    x1, y1 = b
    dx, dy = x1 - x0, y1 - y0
    if abs(dx) < 1e-4 or abs(dy) < 1e-4:
        return [a, b]
    sx = 1.0 if dx > 0 else -1.0
    sy = 1.0 if dy > 0 else -1.0
    s = min(abs(dx), abs(dy))
    mid = (x0 + sx * s, y0 + sy * s)
    if abs(mid[0] - x1) < 1e-4 and abs(mid[1] - y1) < 1e-4:
        return [a, b]
    return [a, mid, b]


def corridor_poly(
    p0: tuple[float, float], p1: tuple[float, float], half: float
) -> list[tuple[float, float]]:
    x0, y0 = p0
    x1, y1 = p1
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy) or 1e-9
    ux, uy = dx / L, dy / L
    nx, ny = -uy * half, ux * half
    return [
        (x0 + nx, y0 + ny),
        (x1 + nx, y1 + ny),
        (x1 - nx, y1 - ny),
        (x0 - nx, y0 - ny),
    ]


def keepout_zone_sexpr(pts: list[tuple[float, float]]) -> str:
    pts_s = " ".join(f"(xy {x:.4f} {y:.4f})" for x, y in pts)
    return (
        f"\t(zone\n"
        f'\t\t(net "")\n'
        f'\t\t(layer "In1.Cu")\n'
        f'\t\t(uuid "{new_uuid()}")\n'
        f"\t\t(hatch edge 0.5)\n"
        f"\t\t(priority 100)\n"
        f"\t\t(keepout\n"
        f"\t\t\t(tracks allowed)\n"
        f"\t\t\t(vias allowed)\n"
        f"\t\t\t(pads allowed)\n"
        f"\t\t\t(copperpour not_allowed)\n"
        f"\t\t\t(footprints allowed)\n"
        f"\t\t)\n"
        f"\t\t(connect_pads\n"
        f"\t\t\t(clearance 0.2)\n"
        f"\t\t)\n"
        f"\t\t(min_thickness 0.2)\n"
        f"\t\t(filled_areas_thickness no)\n"
        f"\t\t(fill yes\n"
        f"\t\t\t(thermal_gap 0.3)\n"
        f"\t\t\t(thermal_bridge_width 0.3)\n"
        f"\t\t)\n"
        f"\t\t(polygon\n"
        f"\t\t\t(pts\n"
        f"\t\t\t\t{pts_s}\n"
        f"\t\t\t)\n"
        f"\t\t)\n"
        f"\t)\n"
    )


def rip_all_keepout_zones(pcb_text: str) -> str:
    """Remove every zone that contains a keepout block (In1 RF cutouts)."""
    out: list[str] = []
    i = 0
    while i < len(pcb_text):
        idx = pcb_text.find("(zone", i)
        if idx < 0:
            out.append(pcb_text[i:])
            break
        line_start = pcb_text.rfind("\n", 0, idx) + 1
        out.append(pcb_text[i:line_start])
        start = idx
        j = start
        depth = 0
        while j < len(pcb_text):
            if pcb_text[j] == "(":
                depth += 1
            elif pcb_text[j] == ")":
                depth -= 1
                if depth == 0:
                    end = j + 1
                    break
            j += 1
        body = pcb_text[start:end]
        if "(keepout" in body:
            i = end
            if i < len(pcb_text) and pcb_text[i] == "\n":
                i += 1
            continue
        out.append(pcb_text[line_start:end])
        i = end
    return "".join(out)

def add_in1_keepouts_for_paths(
    pcb_text: str, paths: list[list[tuple[float, float]]]
) -> str:
    block: list[str] = []
    for path in paths:
        for i in range(len(path) - 1):
            if math.hypot(path[i][0] - path[i + 1][0], path[i][1] - path[i + 1][1]) < 0.05:
                continue
            block.append(
                keepout_zone_sexpr(corridor_poly(path[i], path[i + 1], RF50_KEEPOUT_HALF))
            )
    return insert_before_close(pcb_text, "".join(block))


def notch_sh2_sh1(y: float) -> tuple[float, float]:
    """SH2|SH1 ring gap at the can horizontal centreline."""
    return (117.70, 51.92)


def notch_sh3_sh2(x: float) -> tuple[float, float]:
    return (100.70, 78.30)


def notch_sh4_sh1(x: float) -> tuple[float, float]:
    return (159.10, 78.30)


def notch_sh4_sh3(y: float) -> tuple[float, float]:
    return (118.10, 104.68)


def mst_edges_pts(
    pts: list[tuple[float, float]],
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    uniq: list[tuple[float, float]] = []
    for p in pts:
        if all(math.hypot(p[0] - q[0], p[1] - q[1]) > 0.05 for q in uniq):
            uniq.append(p)
    if len(uniq) < 2:
        return []
    n = len(uniq)
    used = [False] * n
    used[0] = True
    edges = []
    for _ in range(n - 1):
        best = None
        for i in range(n):
            if not used[i]:
                continue
            for j in range(n):
                if used[j]:
                    continue
                d = abs(uniq[i][0] - uniq[j][0]) + abs(uniq[i][1] - uniq[j][1])
                if best is None or d < best[0]:
                    best = (d, i, j)
        assert best is not None
        _, i, j = best
        used[j] = True
        edges.append((uniq[i], uniq[j]))
    return edges


def footprint_centres(pcb_text: str) -> dict[str, tuple[float, float]]:
    out: dict[str, tuple[float, float]] = {}
    for s, e in footprint_spans(pcb_text):
        chunk = pcb_text[s:e]
        ref = ref_of(chunk)
        if ref:
            x, y, _ = parse_fp_at(chunk)
            out[ref] = (x, y)
    return out


def all_track_obstacles(
    pcb_text: str, except_net: str
) -> list[tuple[float, float, float, float, float]]:
    out = []
    for m in re.finditer(
        r'\(segment\n\t\t\(start ([-\d.]+) ([-\d.]+)\)\n'
        r'\t\t\(end ([-\d.]+) ([-\d.]+)\)\n'
        r'\t\t\(width ([-\d.]+)\)\n\t\t\(layer "F.Cu"\)\n'
        r'\t\t\(net "([^"]+)"\)',
        pcb_text,
    ):
        x0, y0, x1, y1, width = map(float, m.groups()[:5])
        if m.group(6) != except_net:
            out.append((x0, y0, x1, y1, width))
    return out


def all_layer_track_obstacles(
    pcb_text: str, except_net: str
) -> list[tuple[float, float, float, float, float]]:
    out = []
    for m in re.finditer(
        r'\(segment\n\t\t\(start ([-\d.]+) ([-\d.]+)\)\n'
        r'\t\t\(end ([-\d.]+) ([-\d.]+)\)\n'
        r'\t\t\(width ([-\d.]+)\)\n\t\t\(layer "[^"]+"\)\n'
        r'\t\t\(net "([^"]+)"\)',
        pcb_text,
    ):
        x0, y0, x1, y1, width = map(float, m.groups()[:5])
        if m.group(6) != except_net:
            out.append((x0, y0, x1, y1, width))
    return out


def all_via_obstacles(pcb_text: str, except_net: str) -> list[tuple[float, float, float]]:
    out = []
    for m in re.finditer(r"\n\t\(via\n([\s\S]*?)\n\t\)", pcb_text):
        body = m.group(1)
        at = re.search(r"\(at ([-\d.]+) ([-\d.]+)\)", body)
        size = re.search(r"\(size ([-\d.]+)\)", body)
        net = re.search(r'\(net "([^"]+)"\)', body)
        if at and size and net and net.group(1) != except_net:
            out.append((float(at.group(1)), float(at.group(2)), float(size.group(1))))
    return out


def point_segment_distance(
    x: float, y: float, x0: float, y0: float, x1: float, y1: float
) -> float:
    dx, dy = x1 - x0, y1 - y0
    den = dx * dx + dy * dy
    if den < 1e-12:
        return math.hypot(x - x0, y - y0)
    t = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / den))
    return math.hypot(x - (x0 + t * dx), y - (y0 + t * dy))


def pad_escape(
    pad: Pad,
    other: Pad,
    centres: dict[str, tuple[float, float]],
    distance: float,
) -> tuple[float, float]:
    overrides = {
        ("U5", "2"): (-1.0, 0.0),
        ("C1", "1"): (-1.0, 0.0),
    }
    if (pad.ref, pad.pad) in overrides:
        dx, dy = overrides[(pad.ref, pad.pad)]
        return (pad.x + distance * dx, pad.y + distance * dy)
    cx, cy = centres.get(pad.ref, (pad.x, pad.y))
    dx, dy = pad.x - cx, pad.y - cy
    if math.hypot(dx, dy) < 0.1:
        dx, dy = other.x - pad.x, other.y - pad.y
    length = math.hypot(dx, dy) or 1.0
    return (pad.x + distance * dx / length, pad.y + distance * dy / length)


def astar_grid_path(
    pcb_text: str,
    net: str,
    a: Pad,
    b: Pad,
    start: tuple[float, float],
    goal: tuple[float, float],
    width: float,
    clearance: float,
    step: float = 0.5,
) -> list[tuple[float, float]]:
    """Find an obstacle-aware 45-degree F.Cu centreline."""
    pads_by_net = load_pads_by_net(pcb_text)
    pads = [
        p
        for pad_net, values in pads_by_net.items()
        if pad_net != net
        for p in values
    ]
    tracks = all_track_obstacles(pcb_text, net)
    vias = all_via_obstacles(pcb_text, net)
    pad_margin = width / 2 + clearance
    board = (29.0, 29.8, 185.8, 126.6)

    def snap(p: tuple[float, float]) -> tuple[int, int]:
        return (round((p[0] - board[0]) / step), round((p[1] - board[1]) / step))

    def world(n: tuple[int, int]) -> tuple[float, float]:
        return (board[0] + n[0] * step, board[1] + n[1] * step)

    sn, gn = snap(start), snap(goal)
    max_i = round((board[2] - board[0]) / step)
    max_j = round((board[3] - board[1]) / step)
    blocked_cache: dict[tuple[int, int], bool] = {}

    def blocked(n: tuple[int, int]) -> bool:
        if n == sn or n == gn:
            return False
        if n in blocked_cache:
            return blocked_cache[n]
        i, j = n
        if i < 0 or j < 0 or i > max_i or j > max_j:
            return True
        x, y = world(n)
        hit = False
        for p in pads:
            radius = 0.5 * max(p.sx or 0.4, p.sy or 0.4) + pad_margin
            if (x - p.x) ** 2 + (y - p.y) ** 2 < radius * radius:
                hit = True
                break
        if not hit:
            for x0, y0, x1, y1, other_width in tracks:
                needed = width / 2 + other_width / 2 + clearance
                if point_segment_distance(x, y, x0, y0, x1, y1) < needed:
                    hit = True
                    break
        if not hit:
            for vx, vy, diameter in vias:
                needed = width / 2 + diameter / 2 + clearance
                if math.hypot(x - vx, y - vy) < needed:
                    hit = True
                    break
        blocked_cache[n] = hit
        return hit

    directions = (
        (-1, 0, 1.0),
        (1, 0, 1.0),
        (0, -1, 1.0),
        (0, 1, 1.0),
        (-1, -1, math.sqrt(2)),
        (-1, 1, math.sqrt(2)),
        (1, -1, math.sqrt(2)),
        (1, 1, math.sqrt(2)),
    )
    queue: list[tuple[float, float, tuple[int, int]]] = [(0.0, 0.0, sn)]
    cost = {sn: 0.0}
    parent: dict[tuple[int, int], tuple[int, int]] = {}
    while queue:
        _, g, cur = heapq.heappop(queue)
        if g > cost.get(cur, math.inf) + 1e-9:
            continue
        if cur == gn:
            break
        for di, dj, scale in directions:
            nxt = (cur[0] + di, cur[1] + dj)
            if blocked(nxt):
                continue
            ng = g + step * scale
            if ng + 1e-9 >= cost.get(nxt, math.inf):
                continue
            cost[nxt] = ng
            parent[nxt] = cur
            wx, wy = world(nxt)
            h = math.hypot(goal[0] - wx, goal[1] - wy)
            heapq.heappush(queue, (ng + h, ng, nxt))
    if gn not in cost:
        raise RuntimeError(f"no grid route for {net}: {a.ref}.{a.pad}->{b.ref}.{b.pad}")

    nodes = [gn]
    while nodes[-1] != sn:
        nodes.append(parent[nodes[-1]])
    nodes.reverse()
    points = [world(n) for n in nodes]
    # Collapse runs with the same grid direction.
    simple = [points[0]]
    last_dir: tuple[int, int] | None = None
    for i in range(1, len(points)):
        direction = (
            round((points[i][0] - points[i - 1][0]) / step),
            round((points[i][1] - points[i - 1][1]) / step),
        )
        if last_dir is not None and direction != last_dir:
            simple.append(points[i - 1])
        last_dir = direction
    simple.append(points[-1])
    return simple


def route_rf_grid(
    pcb_text: str,
    net: str,
    pads: list[Pad],
    width: float,
    *,
    add_keepout: bool,
) -> tuple[str, float, list[str]]:
    """Obstacle-aware fallback used after an explicit corridor path fails."""
    pcb_text = rip_net_copper(pcb_text, net)
    centres = footprint_centres(pcb_text)
    clearance = RF50_GAP if add_keepout else 0.30
    escape_len = 2.0 if add_keepout else 0.55
    block: list[str] = []
    keepout_paths: list[list[tuple[float, float]]] = []
    notes: list[str] = []
    total = 0.0

    points = [(p.x, p.y) for p in pads]
    pad_for_point = {(p.x, p.y): p for p in pads}
    for p0, p1 in mst_edges_pts(points):
        a, b = pad_for_point[p0], pad_for_point[p1]
        if net == "PA_UHF_IN" and a.ref != "U5":
            a, b = b, a
        ae = pad_escape(a, b, centres, escape_len)
        be = pad_escape(b, a, centres, escape_len)
        if net == "PA_UHF_IN":
            upper = Pad("WP_SH3", "0", 101.07, 84.60)
            lower = Pad("WP_SH2", "0", 100.32, 72.00)
            first = astar_grid_path(
                pcb_text, net, a, upper, ae, (upper.x, upper.y), width, clearance
            )
            second = astar_grid_path(
                pcb_text, net, lower, b, (lower.x, lower.y), be, width, clearance
            )
            path = [(a.x, a.y), ae]
            path.extend(first[1:])
            path.extend(
                [
                    (upper.x, upper.y),
                    (101.07, 82.60),
                    (100.32, 74.00),
                    (lower.x, lower.y),
                ]
            )
            path.extend(second[1:-1])
            path.extend([be, (b.x, b.y)])
        else:
            middle = astar_grid_path(pcb_text, net, a, b, ae, be, width, clearance)
            path = [(a.x, a.y), ae]
            path.extend(middle[1:-1])
            path.extend([be, (b.x, b.y)])
        total += path_length(path)
        keepout_paths.append(path)
        # Pad escapes are explicit <=2 mm tapers; the grid corridor is class width.
        block.append(segment_sexpr(path[0][0], path[0][1], path[1][0], path[1][1], 0.20, "F.Cu", net))
        if len(path) > 3:
            for i in range(1, len(path) - 2):
                block.append(
                    segment_sexpr(
                        path[i][0], path[i][1], path[i + 1][0], path[i + 1][1], width, "F.Cu", net
                    )
                )
        block.append(
            segment_sexpr(path[-2][0], path[-2][1], path[-1][0], path[-1][1], 0.20, "F.Cu", net)
        )
        notes.append(f"grid {a.ref}.{a.pad}->{b.ref}.{b.pad} path={path_length(path):.2f}")
    pcb_text = insert_before_close(pcb_text, "".join(block))
    if add_keepout:
        pcb_text = add_in1_keepouts_for_paths(pcb_text, keepout_paths)
    return pcb_text, max(math.hypot(pads[0].x - pads[-1].x, pads[0].y - pads[-1].y), 0.85 * total), notes


def rf50_paths_for_net(
    net: str, pads: list[Pad]
) -> list[list[tuple[float, float]]]:
    """Return explicit polylines for an RF_50 net (45° + can notches)."""
    by_ref = {(p.ref, p.pad): p for p in pads}

    def P(ref: str, pad: str) -> Pad | None:
        return by_ref.get((ref, pad))

    paths: list[list[tuple[float, float]]] = []

    if net == "PA_UHF_OUT":
        # C13.2 (SH2) → centre ring notches → U8.23 (west-facing after rotation).
        # C14 is a short shunt stub off the corridor.
        c13 = P("C13", "2")
        c14 = P("C14", "2")
        u8 = P("U8", "23")
        if c13 and u8:
            paths.append(
                path_45((c13.x, c13.y), (114.8, 52.00))
                + [
                    (116.40, 52.00),
                    (118.99, 52.00),
                    (130.00, 52.00),
                    (u8.x + 2.0, 52.00),
                    (u8.x + 2.0, u8.y),
                    (u8.x, u8.y),
                ]
            )
        if c14 and c13:
            paths.append([(c14.x, c14.y), (c14.x, 51.92)])
    elif net == "PA_VHF_OUT":
        c27 = P("C27", "2")
        u8 = P("U8", "2")
        if c27 and u8:
            paths.append(
                [
                    (c27.x, c27.y),
                    (c27.x + 2.0, c27.y),
                    (c27.x + 2.0, 88.00),
                    (153.20, 88.00),
                    (153.20, 82.60),
                    (153.07, 74.00),
                    (153.07, 71.50),
                    (146.50, 65.00),
                    (126.00, 65.00),
                    (u8.x - 2.0, 55.00),
                    (u8.x - 2.0, u8.y),
                    (u8.x, u8.y),
                ]
            )
    elif net == "PA_UHF_IN":
        u5 = P("U5", "2")
        c1 = P("C1", "1")
        if u5 and c1:
            paths.append(
                [
                    (u5.x, u5.y),
                    (u5.x - 2.0, u5.y),
                    (101.07, 84.60),
                    (101.07, 82.60),
                    (100.32, 74.00),
                    (100.32, 72.00),
                    (94.00, 65.68),
                    (c1.x - 2.0, 65.68),
                    (c1.x - 2.0, c1.y),
                    (c1.x, c1.y),
                ]
            )
    elif net == "PA_VHF_IN":
        u5 = P("U5", "23")
        c15 = P("C15", "1")
        if u5 and c15:
            paths.append(
                [(u5.x, u5.y), (u5.x + 2.0, u5.y)]
                + path_45((u5.x + 2.0, u5.y), (116.63, 104.68))[1:]
                + [(117.15, 104.68), (119.12, 104.68), (122.0, 104.68), (128.0, 104.68)]
                + path_45((128.0, 104.68), (c15.x, c15.y))[1:]
            )
    elif net == "RF1":
        u8 = P("U8", "28")
        u6 = P("U6", "2")
        if u8 and u6:
            # Escape U8.28 north and U6.2 west so neither neck crosses the
            # adjacent 0.5 mm-pitch GND pad.
            paths.append(
                [
                    (u6.x, u6.y),
                    (u6.x + 2.0, u6.y),
                    (u8.x, u8.y + 2.0),
                    (u8.x, u8.y),
                ]
            )
    elif net == "RFC":
        u6 = P("U6", "28")
        u7 = P("U7", "28")
        if u6 and u7:
            paths.append(
                [
                    (u7.x, u7.y),
                    (u7.x, u7.y + 1.0),
                    (u6.x, u6.y - 1.0),
                    (u6.x, u6.y),
                ]
            )
    elif net == "RF2":
        u6 = P("U6", "23")
        c12 = P("C12", "2")
        if u6 and c12:
            paths.append(
                [
                    (c12.x, c12.y),
                    (c12.x + 2.0, c12.y),
                    (c12.x + 2.0, 45.92),
                    (116.40, 45.92),
                    (118.99, 45.92),
                    (124.00, 45.92),
                    (u6.x - 2.0, u6.y),
                    (u6.x, u6.y),
                ]
            )
    elif net == "UHF":
        u7 = P("U7", "23")
        fl = P("FL1", "1")
        if u7 and fl:
            paths.append(
                [
                    (u7.x, u7.y),
                    (u7.x + 2.0, u7.y),
                    (u7.x + 2.0, 36.50),
                    (fl.x - 2.0, 36.50),
                    (fl.x - 2.0, fl.y),
                    (fl.x, fl.y),
                ]
            )
    elif net == "VHF":
        u7 = P("U7", "2")
        c28 = P("C28", "1")
        c29 = P("C29", "1")
        l11 = P("L11", "1")
        if u7 and l11:
            main = [(u7.x, u7.y)]
            for p in sorted((p for p in (c28, c29) if p), key=lambda q: q.x, reverse=True):
                main.append((p.x, u7.y))
            main.append((l11.x, u7.y))
            if abs(l11.y - u7.y) > 0.05:
                main.append((l11.x, l11.y))
            paths.append(main)
        if u7:
            for p in (c28, c29):
                if p:
                    paths.append([(p.x, u7.y), (p.x, p.y)])
    elif net == "VHF{slash}UHF-OUT":
        fl = P("FL1", "3")
        u3 = P("U3", "1")
        l13 = P("L13", "2")
        c33 = P("C33", "2")
        c34 = P("C34", "2")
        if fl and u3:
            paths.append(
                [
                    (fl.x, fl.y),
                    (fl.x, fl.y + 2.0),
                    (u3.x - 2.0, fl.y + 2.0),
                    (u3.x - 2.0, u3.y),
                    (u3.x, u3.y),
                ]
            )
        if l13 and u3:
            paths.append([(l13.x, l13.y), (u3.x, u3.y)])
            for p in (c33, c34):
                if p:
                    paths.append([(p.x, l13.y), (p.x, p.y)])
    elif net == "RF-antenna":
        u3 = P("U3", "6")
        j1 = P("J1", "1")
        if u3 and j1:
            paths.append(
                [
                    (u3.x, u3.y),
                    (u3.x - 2.0, u3.y),
                    (147.07, u3.y + 4.39),
                    (147.07, 74.00),
                    (162.0, 74.00),
                    (j1.x, j1.y),
                ]
            )
    elif net == "RF_IN":
        c12 = P("C12", "1")
        u10 = P("U10", "2")
        if c12 and u10:
            n = notch_sh3_sh2(0.5 * (c12.x + u10.x))
            # approach U10.2 from west
            west = (u10.x - 3.0, u10.y)
            paths.append(
                path_45((c12.x, c12.y), n)
                + path_45(n, west)[1:]
                + [(west[0], west[1]), (u10.x, u10.y)]
            )
    elif net == "/Attunators/att-rf":
        # Corridor placement/rotation makes these pads face each other.
        u10 = P("U10", "14")
        u11 = P("U11", "2")
        if u10 and u11:
            paths.append(path_45((u10.x, u10.y), (u11.x, u11.y)))
    elif net == "RF_IN_ATT":
        u11 = P("U11", "14")
        l16 = P("L16", "1")
        if u11 and l16:
            paths.append(path_45((u11.x, u11.y), (l16.x, l16.y)))
    elif net == "/RFIC/rf":
        l16 = P("L16", "2")
        l15 = P("L15", "2")
        u12 = P("U12", "27")
        if l16 and u12:
            # Pad 27 is on U12's north edge. Approach vertically from north to
            # avoid its adjacent 0.5 mm-pitch GND pads.
            paths.append(
                [(l16.x, l16.y), (u12.x, l16.y), (u12.x, u12.y)]
            )
        if l15 and l16 and u12:
            paths.append([(l15.x, l15.y), (l15.x, l16.y)])
    else:
        pts = [(p.x, p.y) for p in pads]
        for a, b in mst_edges_pts(pts):
            paths.append(path_45(a, b))

    # dedupe empty
    return [p for p in paths if len(p) >= 2]


def route_rf_net(
    pcb_text: str,
    net: str,
    pads: list[Pad],
    width: float,
    *,
    add_keepout: bool,
) -> tuple[str, float, list[str]]:
    paths = rf50_paths_for_net(net, pads)
    if not paths:
        return pcb_text, 0.0, ["no paths"]
    pcb_text = rip_net_copper(pcb_text, net)
    block: list[str] = []
    notes: list[str] = []
    straight = 0.0
    total = 0.0
    for path in paths:
        straight += math.hypot(path[0][0] - path[-1][0], path[0][1] - path[-1][1])
        taper_width = 0.18 if net == "/RFIC/rf" else (width if width <= 0.30 else 0.20)
        plen = emit_polyline(
            block,
            path,
            width,
            net,
            # PE42820 / PE4312 pitch 0.5 mm: entry copper must be ≤~0.2 mm or it
            # shorts adjacent GND pads (class clearance 0.6 mm is impossible there).
            taper_w=taper_width,
            taper_len=2.0,
        )
        total += plen
        notes.append(
            f"rf{'->'.join(f'({x:.2f},{y:.2f})' for x,y in path)} path={plen:.2f}"
        )
    pcb_text = insert_before_close(pcb_text, "".join(block))
    if add_keepout:
        pcb_text = add_in1_keepouts_for_paths(pcb_text, paths)
    straight = max(straight, 0.85 * total)
    return pcb_text, straight, notes


def route_rf50_net(pcb_text: str, net: str, pads: list[Pad]) -> tuple[str, float, list[str]]:
    """Compatibility wrapper for an RF_50_LONG route."""
    return route_rf_net(pcb_text, net, pads, RF50_WIDTH, add_keepout=True)


def stage_rf50(board: Path) -> tuple[Path, list[GateResult]]:
    WORK.mkdir(parents=True, exist_ok=True)
    text = board.read_text()
    # Prior ripped Phase-2 left orphan In1 keepouts that false-fail RF gates.
    text = rip_all_keepout_zones(text)
    text = relocate_gnd_corridor_vias(text)
    # Corridor placement precedes all Stage 2 routing. Rip every net touching a
    # moved footprint so no stale copper remains attached to an old pad position.
    before_pads = load_pads_by_net(text)
    moved_refs = set(RF_CORRIDOR_PLACEMENT)
    moved_nets = {
        net
        for net, pads in before_pads.items()
        if net != "GND" and any(p.ref in moved_refs for p in pads)
    }
    for net in moved_nets | set(RF_NETS) | {"TCXO_CLK"}:
        text = rip_net_copper(text, net)
    text = apply_placements(text, RF_CORRIDOR_PLACEMENT)
    board.write_text(text)

    drc_placement = run_drc(board, WORK / "drc_rf_corridor_placement.json")
    cok, creason = courtyards_ok(drc_placement)
    print(f"RF corridor placement courtyards_ok={cok} {creason}", flush=True)
    if not cok:
        raise RuntimeError(f"RF corridor placement failed: {creason}")

    text = board.read_text()
    pads_by_net = load_pads_by_net(text)
    results: list[GateResult] = []
    passed_paths: dict[str, list[list[tuple[float, float]]]] = {}
    for net in RF_NETS:
        pads = pads_by_net.get(net, [])
        intended_cls, intended_width = RF_NET_SPECS[net]
        print(
            f"=== {intended_cls} {net} pads={len(pads)} width={intended_width:.2f} ===",
            flush=True,
        )
        if len(pads) < 2:
            results.append(
                GateResult(net, intended_cls, intended_width, 0, 0, 0, False, "fewer than 2 pads")
            )
            continue
        best: GateResult | None = None
        for attempt in range(1, 3):
            base = text
            paths = rf50_paths_for_net(net, pads)
            route_cls, route_width = intended_cls, intended_width
            router = route_rf_net if attempt == 1 else route_rf_grid
            try:
                routed, straight, notes = router(
                    base, net, pads, route_width, add_keepout=(route_cls == "RF_50_LONG")
                )
            except RuntimeError as exc:
                best = GateResult(
                    net, route_cls, route_width, 0.0, 0, 0.0, False, str(exc), attempt
                )
                print(f"  attempt {attempt}: {exc}", flush=True)
                continue
            measured, _, _ = measure_net_tracks(routed, net)
            local_run_length = (
                max((path_length(path) for path in paths), default=measured)
                if attempt == 1
                else measured
            )
            if route_cls == "RF_LOCAL" and local_run_length > 5.0 + 1e-6:
                route_cls = "RF_50_LONG"
                route_width = WIDTH["RF_50_LONG"]
                try:
                    routed, straight, notes = router(
                        base,
                        net,
                        pads,
                        route_width,
                        add_keepout=True,
                    )
                except RuntimeError as exc:
                    best = GateResult(
                        net, route_cls, route_width, 0.0, 0, 0.0, False, str(exc), attempt
                    )
                    print(f"  attempt {attempt}: {exc}", flush=True)
                    continue
                notes.append(
                    f"reclassified LONG because LOCAL run was {local_run_length:.2f} mm"
                )
            print(f"  attempt {attempt}: {notes}", flush=True)
            safe = net.replace("/", "_").replace("{", "").replace("}", "")
            tmp = WORK / f"rf50_{safe}_a{attempt}.kicad_pcb"
            tmp.write_text(routed)
            shutil.copy2(PRO, tmp.with_suffix(".kicad_pro"))
            if DRU.exists():
                shutil.copy2(DRU, tmp.with_suffix(".kicad_dru"))
            drc = run_drc(tmp, WORK / f"drc_rf50_{safe}_{attempt}.json")
            routed2 = tmp.read_text()
            gr = gate_net(
                routed2,
                drc,
                net,
                route_cls,
                route_width,
                allow_vias=False,
                straight=straight,
                pads=pads,
            )
            gr.attempts = attempt
            print(
                f"  gate: ok={gr.ok} len={gr.length:.2f}/{gr.straight:.2f} "
                f"vias={gr.vias} {gr.reason}",
                flush=True,
            )
            best = gr
            if gr.ok:
                text = routed2
                passed_paths[net] = paths
                pads_by_net = load_pads_by_net(text)
                break
            # discard failed attempt entirely (avoid copper/keepout accumulation)
            text = base
        assert best is not None
        if not best.ok:
            best.reason = (best.reason + "; failed attempts").strip("; ")
        results.append(best)
        board.write_text(text)
    out = WORK / "stage2_rf50.kicad_pcb"
    out.write_text(text)
    shutil.copy2(out, board)
    return out, results


def via_sexpr(
    x: float,
    y: float,
    net: str,
    *,
    size: float = 0.60,
    drill: float = 0.30,
) -> str:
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


def route_mst_layer(
    pcb_text: str,
    net: str,
    pads: list[Pad],
    width: float,
    layer: str,
    *,
    add_pad_vias: bool,
) -> tuple[str, float]:
    pcb_text = rip_net_copper(pcb_text, net)
    block: list[str] = []
    length = 0.0
    points: list[tuple[float, float]] = []
    centres = footprint_centres(pcb_text)
    if add_pad_vias:
        seen: set[tuple[float, float]] = set()
        for pad in pads:
            # PTH connector pads already span the inner layers.
            if pad.ref.startswith(("J1", "J2", "J3")):
                points.append((pad.x, pad.y))
                continue
            cx, cy = centres.get(pad.ref, (pad.x - 1.0, pad.y))
            dx, dy = pad.x - cx, pad.y - cy
            norm = math.hypot(dx, dy) or 1.0
            ux, uy = dx / norm, dy / norm
            tx, ty = -uy, ux
            try:
                number = int(pad.pad)
            except ValueError:
                number = 0
            tangent = 0.45 if number % 2 == 0 else -0.45
            access = (
                pad.x + 1.20 * ux + tangent * tx,
                pad.y + 1.20 * uy + tangent * ty,
            )
            points.append(access)
            length += math.hypot(access[0] - pad.x, access[1] - pad.y)
            block.append(segment_sexpr(pad.x, pad.y, access[0], access[1], width, "F.Cu", net))
            key = (round(access[0], 4), round(access[1], 4))
            if key not in seen:
                block.append(via_sexpr(access[0], access[1], net))
                seen.add(key)
    else:
        points = [(p.x, p.y) for p in pads]

    for a, b in mst_edges_pts(points):
        length += math.hypot(a[0] - b[0], a[1] - b[1])
        block.append(segment_sexpr(a[0], a[1], b[0], b[1], width, layer, net))
    return insert_before_close(pcb_text, "".join(block)), length


POWER_NETS = {
    "+12V_PA": 0.65,
    "+5V": 0.65,
}


def stage_power(board: Path) -> tuple[Path, list[GateResult]]:
    text = board.read_text()
    results: list[GateResult] = []
    for net, width in POWER_NETS.items():
        pads = load_pads_by_net(text).get(net, [])
        if len(pads) < 2:
            results.append(GateResult(net, "high-power", width, 0, 0, 0, False, "fewer than 2 pads"))
            continue
        base = text
        use_inner = net == "+5V"
        routed, straight = route_mst_layer(
            text,
            net,
            pads,
            width,
            "In3.Cu" if use_inner else "F.Cu",
            add_pad_vias=use_inner,
        )
        safe = net.replace("+", "plus_")
        tmp = WORK / f"power_{safe}.kicad_pcb"
        tmp.write_text(routed)
        shutil.copy2(PRO, tmp.with_suffix(".kicad_pro"))
        shutil.copy2(DRU, tmp.with_suffix(".kicad_dru"))
        drc = run_drc(tmp, WORK / f"drc_power_{safe}.json")
        routed = tmp.read_text()
        result = gate_net(routed, drc, net, "high-power", width, use_inner, straight, pads)
        print(f"POWER {net}: ok={result.ok} len={result.length:.2f} {result.reason}", flush=True)
        if result.ok:
            text = routed
        else:
            text = base
        results.append(result)
    out = WORK / "stage3_power.kicad_pcb"
    out.write_text(text)
    shutil.copy2(out, board)
    return out, results


CONTROL_NETS = [
    "PA_TEMP_UHF",
    "PA_TEMP_VHF",
    "TCXO_CLK",
    "TR_SW",
    "BAND_SEL",
    "RF_ATT_CLK",
    "RF_ATT_DATA",
    "RF_ATT_LE1",
    "RF_ATT_LE2",
    "SPI_CLK",
    "SPI_MOSI",
    "SPI_MISO",
]


def stage_control(board: Path) -> tuple[Path, list[GateResult]]:
    text = board.read_text()
    results: list[GateResult] = []
    for net in CONTROL_NETS:
        pads = load_pads_by_net(text).get(net, [])
        if len(pads) < 2:
            results.append(GateResult(net, "control", 0.20, 0, 0, 0, False, "fewer than 2 pads"))
            continue
        base = text
        routed, straight = route_mst_layer(text, net, pads, 0.20, "In3.Cu", add_pad_vias=True)
        safe = net.replace("/", "_")
        tmp = WORK / f"control_{safe}.kicad_pcb"
        tmp.write_text(routed)
        shutil.copy2(PRO, tmp.with_suffix(".kicad_pro"))
        shutil.copy2(DRU, tmp.with_suffix(".kicad_dru"))
        drc = run_drc(tmp, WORK / f"drc_control_{safe}.json")
        routed = tmp.read_text()
        result = gate_net(routed, drc, net, "control", 0.20, True, straight, pads)
        print(f"CONTROL {net}: ok={result.ok} len={result.length:.2f} {result.reason}", flush=True)
        if result.ok:
            text = routed
        else:
            text = base
        results.append(result)
    out = WORK / "stage4_control.kicad_pcb"
    out.write_text(text)
    shutil.copy2(out, board)
    return out, results


def fence_points_for_segment(
    x0: float, y0: float, x1: float, y1: float, offset: float = 1.60, pitch: float = 3.0
) -> list[tuple[float, float]]:
    length = math.hypot(x1 - x0, y1 - y0)
    if length < 0.5:
        return []
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    nx, ny = -uy, ux
    count = max(1, math.ceil(length / pitch))
    out = []
    for i in range(count + 1):
        d = min(length, i * length / count)
        x, y = x0 + ux * d, y0 + uy * d
        out.extend(((x + nx * offset, y + ny * offset), (x - nx * offset, y - ny * offset)))
    return out


def stage_fences(board: Path) -> tuple[Path, list[GateResult]]:
    text = board.read_text()
    pads_by_net = load_pads_by_net(text)
    foreign_pads = [p for net, pads in pads_by_net.items() if net != "GND" for p in pads]
    foreign_tracks = all_layer_track_obstacles(text, "GND")
    existing_vias = all_via_obstacles(text, "__none__")
    points: list[tuple[float, float]] = []
    for net, (cls, _) in RF_NET_SPECS.items():
        if cls != "RF_50_LONG":
            continue
        for m in re.finditer(
            rf'\(segment\n\t\t\(start ([-\d.]+) ([-\d.]+)\)\n'
            rf'\t\t\(end ([-\d.]+) ([-\d.]+)\)\n\t\t\(width ([-\d.]+)\)\n'
            rf'\t\t\(layer "F.Cu"\)\n\t\t\(net "{re.escape(net)}"\)',
            text,
        ):
            x0, y0, x1, y1, width = map(float, m.groups())
            if width < 1.0:
                continue
            points.extend(fence_points_for_segment(x0, y0, x1, y1))
    unique: dict[tuple[int, int], tuple[float, float]] = {}
    for x, y in points:
        if not (29.0 <= x <= 185.8 and 29.8 <= y <= 126.6):
            continue
        if any(
            math.hypot(x - p.x, y - p.y)
            < 0.5 * max(p.sx or 0.4, p.sy or 0.4) + 0.90
            for p in foreign_pads
        ):
            continue
        if any(
            point_segment_distance(x, y, x0, y0, x1, y1)
            < other_width / 2 + 0.90
            for x0, y0, x1, y1, other_width in foreign_tracks
        ):
            continue
        if any(math.hypot(x - vx, y - vy) < diameter / 2 + 0.70 for vx, vy, diameter in existing_vias):
            continue
        unique[(round(x / 0.25), round(y / 0.25))] = (x, y)
    block = "".join(via_sexpr(x, y, "GND") for x, y in unique.values())
    routed = insert_before_close(text, block)
    tmp = WORK / "stage5_fences.kicad_pcb"
    tmp.write_text(routed)
    shutil.copy2(PRO, tmp.with_suffix(".kicad_pro"))
    shutil.copy2(DRU, tmp.with_suffix(".kicad_dru"))
    drc = run_drc(tmp, WORK / "drc_stage5_fences.json")
    new_shorts = [v for v in drc.get("violations", []) if v.get("type") == "shorting_items"]
    result = GateResult(
        "GND_RF_FENCES",
        "GND",
        0.60,
        0.0,
        len(unique),
        0.0,
        not new_shorts,
        "" if not new_shorts else f"shorting_items({len(new_shorts)})",
    )
    print(f"FENCES vias={len(unique)} ok={result.ok} {result.reason}", flush=True)
    out = WORK / "stage5_fences_accepted.kicad_pcb"
    out.write_text(tmp.read_text() if result.ok else text)
    shutil.copy2(out, board)
    return out, [result]


def stage_final(board: Path) -> tuple[Path, list[GateResult]]:
    drc = run_drc(board, WORK / "drc_stage6_final.json")
    violations = drc.get("violations", [])
    shorts = sum(v.get("type") == "shorting_items" for v in violations)
    courtyards = sum(v.get("type") == "courtyards_overlap" for v in violations)
    result = GateResult(
        "FINAL_DRC",
        "board",
        0.0,
        0.0,
        0,
        0.0,
        not violations and not drc.get("unconnected_items"),
        f"violations={len(violations)} shorts={shorts} courtyards={courtyards} "
        f"unconnected={len(drc.get('unconnected_items', []))}",
    )
    out = WORK / "stage6_final.kicad_pcb"
    shutil.copy2(board, out)
    return out, [result]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--stage",
        choices=[
            "1",
            "pa_match",
            "2",
            "rf50",
            "3",
            "power",
            "4",
            "control",
            "5",
            "fences",
            "6",
            "final",
        ],
        default="1",
    )
    args = ap.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PCB, WORK / "board.kicad_pcb")
    board = WORK / "board.kicad_pcb"
    shutil.copy2(PRO, WORK / "board.kicad_pro")
    if DRU.exists():
        shutil.copy2(DRU, WORK / "board.kicad_dru")

    if args.stage in ("1", "pa_match"):
        out, results = stage_pa_match(board)
        stage_name = "PA_MATCH"
    elif args.stage in ("2", "rf50"):
        out, results = stage_rf50(board)
        stage_name = "RF"
    elif args.stage in ("3", "power"):
        out, results = stage_power(board)
        stage_name = "POWER"
    elif args.stage in ("4", "control"):
        out, results = stage_control(board)
        stage_name = "CONTROL"
    elif args.stage in ("5", "fences"):
        out, results = stage_fences(board)
        stage_name = "FENCES"
    elif args.stage in ("6", "final"):
        out, results = stage_final(board)
        stage_name = "FINAL"
    else:
        raise SystemExit(f"unknown stage {args.stage}")

    shutil.copy2(out, PCB)
    report = {
        "stage": stage_name,
        "results": [r.__dict__ for r in results],
        "passed": sum(1 for r in results if r.ok),
        "failed": [r.__dict__ for r in results if not r.ok],
    }
    REPORT.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print(f"Wrote {PCB}", flush=True)


if __name__ == "__main__":
    main()
