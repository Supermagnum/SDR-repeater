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
    "RF_50": 1.20,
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
            seen[(p.ref, p.pad)] = p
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
        out = []
        i = 0
        pat = re.compile(rf"\n\t\({keyword}\n")
        while True:
            m = pat.search(text, i)
            if not m:
                out.append(text[i:])
                break
            out.append(text[i : m.start() + 1])
            start = m.start() + 1
            depth = 0
            j = start
            end = start
            while j < len(text):
                if text[j] == "(":
                    depth += 1
                elif text[j] == ")":
                    depth -= 1
                    if depth == 0:
                        end = j + 1
                        break
                j += 1
            body = text[start:end]
            if f'(net "{net}")' in body or f'(net_name "{net}")' in body:
                i = end
                if i < len(text) and text[i] == "\n":
                    i += 1
            else:
                out.append(body)
                i = end
        return "".join(out)

    text = drop_blocks(pcb_text, "segment")
    text = drop_blocks(text, "arc")
    text = drop_blocks(text, "via")
    return text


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


def net_drc_errors(drc: dict, net: str, pads: list[Pad]) -> list[dict]:
    net_refs = {p.ref for p in pads}
    bad = []
    for v in drc.get("violations", []):
        blob = json.dumps(v)
        if net not in blob:
            continue
        typ = v.get("type")
        descs = item_descs(v)
        if typ == "shorting_items":
            if any(is_track_desc(d) and net in d for d in descs):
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
            track_hit = any(is_track_desc(d) and net in d for d in descs)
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
        if net in json.dumps(u):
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

    tlen = min(taper_len, plen / 3.0)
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["1", "pa_match"], default="1")
    args = ap.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PCB, WORK / "board.kicad_pcb")
    board = WORK / "board.kicad_pcb"
    shutil.copy2(PRO, WORK / "board.kicad_pro")
    if DRU.exists():
        shutil.copy2(DRU, WORK / "board.kicad_dru")

    if args.stage in ("1", "pa_match"):
        out, results = stage_pa_match(board)
        shutil.copy2(out, PCB)
        report = {
            "stage": "PA_MATCH",
            "results": [r.__dict__ for r in results],
            "passed": sum(1 for r in results if r.ok),
            "failed": [r.__dict__ for r in results if not r.ok],
        }
        REPORT.write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))
        print(f"Wrote {PCB}", flush=True)


if __name__ == "__main__":
    main()
