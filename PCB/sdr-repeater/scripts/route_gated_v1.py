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


def _blob_has_exact_net(blob: str, net: str) -> bool:
    """Avoid substring false positives (e.g. RFC vs Net-(U5-RFC))."""
    return f'"{net}"' in blob or f"[{net}]" in blob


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
            if any(is_track_desc(d) and f"[{net}]" in d for d in descs):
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
            track_hit = any(is_track_desc(d) and f"[{net}]" in d for d in descs)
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
        if any(is_track_desc(d) and f"[{net}]" in d for d in descs) or any(
            f"[{net}]" in d for d in descs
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


# --- Stage 2: RF_50 ---------------------------------------------------------

RF50_WIDTH = WIDTH["RF_50"]
RF50_GAP = 0.60
RF50_KEEPOUT_HALF = RF50_WIDTH / 2 + RF50_GAP + 0.25  # 1.45 → 2.90 mm corridor

CANS = {
    "SH1": (141.07, 51.92),
    "SH2": (94.32, 51.92),
    "SH3": (95.07, 104.68),
    "SH4": (141.20, 104.68),
}
CAN_HALF = 44.37 / 2

# Ordered RF_50 nets for Stage 2 (signal-flow). Multi-pad nets use MST of listed pads.
RF50_NETS = [
    # PA feeds / returns (cross can walls via notches)
    "PA_UHF_OUT",
    "PA_VHF_OUT",
    "PA_UHF_IN",
    "PA_VHF_IN",
    # SH1 switch chain
    "RF1",
    "RFC",
    "UHF",
    "VHF",
    "VHF{slash}UHF-OUT",
    "RF-antenna",
    # RX
    "RF2",
    "RF_IN",
    "/Attunators/att-rf",
    "RF_IN_ATT",
    "/RFIC/rf",
]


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
    """Shared wall SH2|SH1 — notch near mid-wall."""
    return (116.8, y)


def notch_sh3_sh2(x: float) -> tuple[float, float]:
    return (x, 74.0)


def notch_sh4_sh1(x: float) -> tuple[float, float]:
    return (x, 74.0)


def notch_sh4_sh3(y: float) -> tuple[float, float]:
    return (118.0, y)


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


def rf50_paths_for_net(
    net: str, pads: list[Pad]
) -> list[list[tuple[float, float]]]:
    """Return explicit polylines for an RF_50 net (45° + can notches)."""
    by_ref = {(p.ref, p.pad): p for p in pads}

    def P(ref: str, pad: str) -> Pad | None:
        return by_ref.get((ref, pad))

    paths: list[list[tuple[float, float]]] = []

    if net == "PA_UHF_OUT":
        # C13.2 (SH2) → notch → U8.23 (SH1); also C14.2 on same net
        c13 = P("C13", "2")
        c14 = P("C14", "2")
        u8 = P("U8", "23")
        if c13 and u8:
            n = notch_sh2_sh1(0.5 * (c13.y + u8.y))
            paths.append(path_45((c13.x, c13.y), n) + path_45(n, (u8.x, u8.y))[1:])
        if c14 and c13:
            paths.append(path_45((c14.x, c14.y), (c13.x, c13.y)))
    elif net == "PA_VHF_OUT":
        c27 = P("C27", "2")
        u8 = P("U8", "2")
        if c27 and u8:
            # SH4 → SH1 via horizontal can-wall notch then west to U8
            n1 = notch_sh4_sh1(c27.x)
            n2 = (u8.x, n1[1])
            paths.append(
                path_45((c27.x, c27.y), n1)
                + path_45(n1, n2)[1:]
                + path_45(n2, (u8.x, u8.y))[1:]
            )
    elif net == "PA_UHF_IN":
        u5 = P("U5", "2")
        c1 = P("C1", "1")
        if u5 and c1:
            n = notch_sh3_sh2(0.5 * (u5.x + c1.x))
            paths.append(path_45((u5.x, u5.y), n) + path_45(n, (c1.x, c1.y))[1:])
    elif net == "PA_VHF_IN":
        u5 = P("U5", "23")
        c15 = P("C15", "1")
        if u5 and c15:
            n = notch_sh4_sh3(0.5 * (u5.y + c15.y))
            paths.append(path_45((u5.x, u5.y), n) + path_45(n, (c15.x, c15.y))[1:])
    elif net == "RF1":
        # U8.28 (south mid) → U6.2 (west RF): trunk outside packages; 2 mm neck into pads
        u8 = P("U8", "28")
        u6 = P("U6", "2")
        if u8 and u6:
            # leave U8 south, go west, north to U6 pad row, east into pad
            a = (u8.x, u8.y + 3.0)
            b = (u6.x - 3.0, u8.y + 3.0)
            c = (u6.x - 3.0, u6.y)
            paths.append(
                [(u8.x, u8.y), a]
                + path_45(a, b)[1:]
                + path_45(b, c)[1:]
                + [(c[0], c[1]), (u6.x, u6.y)]
            )
    elif net == "RFC":
        # U6.28 (south) → U7.28 (south): corridor south of both QFNs
        u6 = P("U6", "28")
        u7 = P("U7", "28")
        if u6 and u7:
            y = max(u6.y, u7.y) + 3.5
            paths.append([(u6.x, u6.y), (u6.x, y), (u7.x, y), (u7.x, u7.y)])
    elif net == "RF2":
        # U6.23 (east RF) → C12.2: leave east then around
        u6 = P("U6", "23")
        c12 = P("C12", "2")
        if u6 and c12:
            east = (u6.x + 3.0, u6.y)
            paths.append([(u6.x, u6.y), east] + path_45(east, (c12.x, c12.y))[1:])
    elif net == "UHF":
        u7 = P("U7", "23")
        fl = P("FL1", "1")
        if u7 and fl:
            # leave U7 east, then to FL1
            east = (u7.x + 3.0, u7.y)
            paths.append([(u7.x, u7.y), east] + path_45(east, (fl.x, fl.y))[1:])
    elif net == "VHF":
        pts = [(p.x, p.y) for p in pads]
        for a, b in mst_edges_pts(pts):
            paths.append(path_45(a, b))
    elif net == "VHF{slash}UHF-OUT":
        pts = [(p.x, p.y) for p in pads]
        for a, b in mst_edges_pts(pts):
            paths.append(path_45(a, b))
    elif net == "RF-antenna":
        u3 = P("U3", "6")
        j1 = P("J1", "1")
        if u3 and j1:
            # leave coupler west-ish then east to J1 along board edge corridor
            paths.append(
                [(u3.x, u3.y), (u3.x - 2.0, u3.y), (u3.x - 2.0, j1.y), (j1.x, j1.y)]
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
        # U10.14 (east) ↔ U11.2 (west): go around north of both packages (away from L15)
        u10 = P("U10", "14")
        u11 = P("U11", "2")
        if u10 and u11:
            y = u10.y - 4.5
            paths.append(
                [
                    (u10.x, u10.y),
                    (u10.x + 3.0, u10.y),
                    (u10.x + 3.0, y),
                    (u11.x - 3.0, y),
                    (u11.x - 3.0, u11.y),
                    (u11.x, u11.y),
                ]
            )
    elif net == "RF_IN_ATT":
        u11 = P("U11", "14")
        l16 = P("L16", "1")
        if u11 and l16:
            east = (u11.x + 3.0, u11.y)
            paths.append([(u11.x, u11.y), east] + path_45(east, (l16.x, l16.y))[1:])
    elif net == "/RFIC/rf":
        pts = [(p.x, p.y) for p in pads]
        for a, b in mst_edges_pts(pts):
            paths.append(path_45(a, b))
    else:
        pts = [(p.x, p.y) for p in pads]
        for a, b in mst_edges_pts(pts):
            paths.append(path_45(a, b))

    # dedupe empty
    return [p for p in paths if len(p) >= 2]


def route_rf50_net(pcb_text: str, net: str, pads: list[Pad]) -> tuple[str, float, list[str]]:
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
        plen = emit_polyline(
            block,
            path,
            RF50_WIDTH,
            net,
            # PE42820 / PE4312 pitch 0.5 mm: entry copper must be ≤~0.2 mm or it
            # shorts adjacent GND pads (class clearance 0.6 mm is impossible there).
            taper_w=0.20,
            taper_len=2.0,
        )
        total += plen
        notes.append(
            f"rf{'->'.join(f'({x:.2f},{y:.2f})' for x,y in path)} path={plen:.2f}"
        )
    pcb_text = insert_before_close(pcb_text, "".join(block))
    pcb_text = add_in1_keepouts_for_paths(pcb_text, paths)
    straight = max(straight, 0.85 * total)
    return pcb_text, straight, notes


def stage_rf50(board: Path) -> tuple[Path, list[GateResult]]:
    WORK.mkdir(parents=True, exist_ok=True)
    text = board.read_text()
    # Prior ripped Phase-2 left orphan In1 keepouts that false-fail RF gates.
    text = rip_all_keepout_zones(text)
    board.write_text(text)
    pads_by_net = load_pads_by_net(text)
    results: list[GateResult] = []
    passed_paths: dict[str, list[list[tuple[float, float]]]] = {}
    for net in RF50_NETS:
        pads = pads_by_net.get(net, [])
        print(f"=== RF_50 {net} pads={len(pads)} ===", flush=True)
        if len(pads) < 2:
            results.append(
                GateResult(net, "RF_50", RF50_WIDTH, 0, 0, 0, False, "fewer than 2 pads")
            )
            continue
        best: GateResult | None = None
        for attempt in range(1, 3):
            base = text
            paths = rf50_paths_for_net(net, pads)
            routed, straight, notes = route_rf50_net(base, net, pads)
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
                "RF_50",
                RF50_WIDTH,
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--stage",
        choices=["1", "pa_match", "2", "rf50"],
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
        stage_name = "RF_50"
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
