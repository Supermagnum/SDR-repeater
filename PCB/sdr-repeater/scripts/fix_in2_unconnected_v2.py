#!/usr/bin/env python3
"""layout-v1 pass2: fix SPI_MISO after In2 move; incremental RF/signal routes; fences."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

os.environ.setdefault("WX_LOG_LEVEL", "0")
import pcbnew

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
PRO = ROOT / "sdr-repeater.kicad_pro"
REPO = ROOT.parents[1]
WORK = Path("/tmp/sdr-in2-unc2")
WORK.mkdir(parents=True, exist_ok=True)
PRO_BAK = WORK / "pro.bak"
SNAP = WORK / "snap.kicad_pcb"
IMG = REPO / "docs" / "img" / "layout"

CANS = {"SH1": (141.07, 51.92), "SH2": (94.32, 51.92), "SH3": (95.07, 104.68), "SH4": (141.20, 104.68)}
HALF = 22.185
VIA_SIZE, VIA_DRILL, VIA_R = 0.45, 0.20, 0.225


def log(*a):
    print(*a, flush=True)


def mm(v):
    return pcbnew.FromMM(v)


def to_mm(v):
    return pcbnew.ToMM(v)


def V(x, y):
    return pcbnew.VECTOR2I(mm(x), mm(y))


def hypot(x0, y0, x1, y1):
    return math.hypot(x1 - x0, y1 - y0)


@contextmanager
def quiet_wx():
    devnull = open(os.devnull, "w")
    old = os.dup(2)
    try:
        os.dup2(devnull.fileno(), 2)
        yield
    finally:
        os.dup2(old, 2)
        os.close(old)
        devnull.close()


def LoadBoard(path=PCB):
    with quiet_wx():
        return pcbnew.LoadBoard(str(path))


def save(board):
    board.Save(str(PCB))
    shutil.copy2(PRO_BAK, PRO)


def snap_save():
    shutil.copy2(PCB, SNAP)


def snap_restore():
    shutil.copy2(SNAP, PCB)
    shutil.copy2(PRO_BAK, PRO)


def drc(tag, refill=False):
    out = WORK / f"{tag}.json"
    cmd = ["kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "--output", str(out), str(PCB)]
    if refill:
        cmd = [
            "kicad-cli",
            "pcb",
            "drc",
            "--format",
            "json",
            "--severity-all",
            "--refill-zones",
            "--save-board",
            "--output",
            str(out),
            str(PCB),
        ]
    subprocess.run(cmd, capture_output=True)
    if refill:
        shutil.copy2(PRO_BAK, PRO)
    d = json.loads(out.read_text())
    c = Counter(v["type"] for v in d["violations"])
    c["unconnected_items"] = len(d["unconnected_items"])
    c["shorting_items"] = c.get("shorting_items", 0)
    return d, c


def net_item(board, name):
    return board.GetNetInfo().GetNetItem(name)


def add_track(board, net, layer, x0, y0, x1, y1, w):
    if hypot(x0, y0, x1, y1) < 1e-4:
        return None
    t = pcbnew.PCB_TRACK(board)
    t.SetNet(net_item(board, net))
    t.SetLayer(layer)
    t.SetWidth(mm(w))
    t.SetStart(V(x0, y0))
    t.SetEnd(V(x1, y1))
    board.Add(t)
    return t


def add_via(board, net, x, y):
    v = pcbnew.PCB_VIA(board)
    v.SetNet(net_item(board, net))
    v.SetPosition(V(x, y))
    v.SetWidth(mm(VIA_SIZE))
    v.SetDrill(mm(VIA_DRILL))
    try:
        v.SetViaType(pcbnew.VIATYPE_THROUGH)
    except Exception:
        pass
    board.Add(v)
    return v


def refill(board):
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())


def in_can(x, y):
    for n, (cx, cy) in CANS.items():
        if abs(x - cx) <= HALF and abs(y - cy) <= HALF:
            return n
    return None


def seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return hypot(px, py, x1, y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
    return hypot(px, py, x1 + t * dx, y1 + t * dy)


def keep(tag, mut):
    snap_save()
    b = LoadBoard()
    mut(b)
    refill(b)
    save(b)
    d, c = drc(tag)
    if c.get("shorting_items", 0) > 0:
        log(f"  REVERT {tag} shorts={c['shorting_items']}")
        for v in d["violations"]:
            if v["type"] == "shorting_items":
                log("   ", [it.get("description") for it in v.get("items", [])][:2])
        snap_restore()
        return False, c
    log(f"  KEEP {tag} unc={c['unconnected_items']} clr={c.get('clearance',0)}")
    snap_save()
    return True, c


def unconnected_by_net(d):
    by = Counter()
    for u in d["unconnected_items"]:
        nets = set()
        for it in u.get("items") or []:
            m = re.search(r"\[([^\]]+)\]", it.get("description", ""))
            if m:
                nets.add(m.group(1))
        for n in nets or ["UNKNOWN"]:
            by[n] += 1
    return by


# --- fixes ---


def fix_spi_miso_vias():
    def mut(board):
        # Junctions where In2 and In3 SPI_MISO meet without vias
        for xy in ((128.50, 69.80), (111.00, 76.80), (122.00, 76.30)):
            # skip if via already there
            hit = False
            for t in board.GetTracks():
                if t.Type() != pcbnew.PCB_VIA_T:
                    continue
                if t.GetNetname() != "SPI_MISO":
                    continue
                if hypot(to_mm(t.GetPosition().x), to_mm(t.GetPosition().y), *xy) < 0.3:
                    hit = True
                    break
            if not hit:
                add_via(board, "SPI_MISO", *xy)
                log(f"  SPI_MISO via {xy}")

    return keep("spi_miso_vias", mut)


def try_tracks(tag, net, segs, layer_name="F.Cu"):
    """segs: list of (x0,y0,x1,y1,w)"""

    def mut(board):
        layer = board.GetLayerID(layer_name)
        for x0, y0, x1, y1, w in segs:
            add_track(board, net, layer, x0, y0, x1, y1, w)
        log(f"  try {tag} {net} nsegs={len(segs)}")

    return keep(tag, mut)


def try_via_track(tag, net, fx, fy, ix, iy, in_layer, fw=0.25, iw=0.30):
    def mut(board):
        fcu = board.GetLayerID("F.Cu")
        il = board.GetLayerID(in_layer)
        add_track(board, net, fcu, fx, fy, ix, iy, fw) if hypot(fx, fy, ix, iy) > 1e-3 else None
        add_via(board, net, ix, iy)
        log(f"  try {tag}")

    return keep(tag, mut)


def route_sh1_filter_incremental():
    kept = []
    # Use In3 underpass for long C29 hop to dodge UHF at y=55.19
    # L11.2 (121.213,58) → F stub south → via → In3 east → via → C31.1 / L12.1
    jobs = [
        (
            "c29_l11_via",
            "Net-(C29-Pad2)",
            [
                (121.213, 58.000, 121.213, 56.500, 0.30),
            ],
        ),
    ]
    # Step A: stub + via at (121.213, 56.5)
    def mut_a(board):
        fcu = board.GetLayerID("F.Cu")
        add_track(board, "Net-(C29-Pad2)", fcu, 121.213, 58.000, 121.213, 56.500, 0.30)
        add_via(board, "Net-(C29-Pad2)", 121.213, 56.500)

    ok, _ = keep("c29_via_l11", mut_a)
    if ok:
        kept.append("c29_via_l11")
    else:
        return kept

    # Step B: In3 to east via near C31, avoiding PA_UHF_IN at x=97 (we're at x=121+)
    def mut_b(board):
        in3 = board.GetLayerID("In3.Cu")
        fcu = board.GetLayerID("F.Cu")
        # path on In3: (121.213,56.5) → (142.725,56.5) → via
        add_track(board, "Net-(C29-Pad2)", in3, 121.213, 56.500, 142.725, 56.500, 0.30)
        add_via(board, "Net-(C29-Pad2)", 142.725, 56.500)
        # F stubs to C31.1 and toward L12 / C29
        add_track(board, "Net-(C29-Pad2)", fcu, 142.725, 56.500, 142.725, 55.000, 0.30)
        add_track(board, "Net-(C29-Pad2)", fcu, 142.725, 55.000, 146.000, 55.000, 0.30)
        add_track(board, "Net-(C29-Pad2)", fcu, 146.000, 55.000, 146.000, 55.788, 0.30)

    ok, _ = keep("c29_in3_east", mut_b)
    if ok:
        kept.append("c29_in3_east")
    else:
        # try shorter / south In3
        def mut_b2(board):
            in3 = board.GetLayerID("In3.Cu")
            fcu = board.GetLayerID("F.Cu")
            add_track(board, "Net-(C29-Pad2)", in3, 121.213, 56.500, 121.213, 53.500, 0.30)
            add_track(board, "Net-(C29-Pad2)", in3, 121.213, 53.500, 142.725, 53.500, 0.30)
            add_via(board, "Net-(C29-Pad2)", 142.725, 53.500)
            add_track(board, "Net-(C29-Pad2)", fcu, 142.725, 53.500, 142.725, 55.000, 0.30)
            add_track(board, "Net-(C29-Pad2)", fcu, 142.725, 55.000, 146.000, 55.000, 0.30)
            add_track(board, "Net-(C29-Pad2)", fcu, 146.000, 55.000, 146.000, 55.788, 0.30)

        ok, _ = keep("c29_in3_south", mut_b2)
        if ok:
            kept.append("c29_in3_south")
        else:
            return kept

    # C29.2 stub from nearest copper — find via/track and connect
    def mut_c29pad(board):
        fcu = board.GetLayerID("F.Cu")
        # C29.2 is (124.5,52.775); drop via near it on In3 to existing In3 run if present
        # Connect on F: from (124.5,56.5) if we can place via on In3 bus
        # Check if In3 bus at y=56.5 or 53.5 exists
        in3 = board.GetLayerID("In3.Cu")
        ybus = None
        for t in board.GetTracks():
            if t.GetNetname() != "Net-(C29-Pad2)" or t.Type() == pcbnew.PCB_VIA_T:
                continue
            if t.GetLayer() != in3:
                continue
            a, b = t.GetStart(), t.GetEnd()
            y0, y1 = to_mm(a.y), to_mm(b.y)
            if abs(y0 - y1) < 0.2:
                ybus = y0
                break
        if ybus is None:
            ybus = 56.5
        add_via(board, "Net-(C29-Pad2)", 124.500, ybus)
        add_track(board, "Net-(C29-Pad2)", in3, 121.213, ybus, 124.500, ybus, 0.30)
        add_track(board, "Net-(C29-Pad2)", fcu, 124.500, ybus, 124.500, 52.775, 0.30)

    ok, _ = keep("c29_pad_stub", mut_c29pad)
    if ok:
        kept.append("c29_pad_stub")

    # Net C31: L12.2 - C31.2 - C32.2 - C33.1 - L13.1  (local F.Cu, thin)
    def mut_c31(board):
        fcu = board.GetLayerID("F.Cu")
        n = "Net-(C31-Pad2)"
        # L12.2(146,54.212) to C31.2(144.275,55) — short west-north
        add_track(board, n, fcu, 146.000, 54.212, 146.000, 54.700, 0.30)
        add_track(board, n, fcu, 146.000, 54.700, 144.275, 54.700, 0.30)
        add_track(board, n, fcu, 144.275, 54.700, 144.275, 55.000, 0.30)
        # to C32.2(149.275,52.5)
        add_track(board, n, fcu, 146.000, 54.700, 149.275, 54.700, 0.30)
        add_track(board, n, fcu, 149.275, 54.700, 149.275, 52.500, 0.30)
        # to C33.1(149,59.425) and L13.1(150.213,56)
        add_track(board, n, fcu, 149.275, 54.700, 149.275, 56.000, 0.30)
        add_track(board, n, fcu, 149.275, 56.000, 149.000, 56.000, 0.30)
        add_track(board, n, fcu, 149.000, 56.000, 149.000, 59.425, 0.30)
        add_track(board, n, fcu, 149.275, 56.000, 150.213, 56.000, 0.30)

    ok, _ = keep("c31_local", mut_c31)
    if ok:
        kept.append("c31_local")
    else:
        # even thinner / piecemeal
        pieces = [
            (
                "c31_a",
                [
                    (146.000, 54.212, 146.000, 54.700, 0.25),
                    (146.000, 54.700, 144.275, 54.700, 0.25),
                    (144.275, 54.700, 144.275, 55.000, 0.25),
                ],
            ),
            (
                "c31_b",
                [
                    (146.000, 54.700, 149.275, 54.700, 0.25),
                    (149.275, 54.700, 149.275, 52.500, 0.25),
                ],
            ),
            (
                "c31_c",
                [
                    (149.275, 54.700, 149.275, 56.000, 0.25),
                    (149.275, 56.000, 150.213, 56.000, 0.25),
                ],
            ),
            (
                "c31_d",
                [
                    (149.275, 56.000, 149.000, 56.000, 0.25),
                    (149.000, 56.000, 149.000, 59.425, 0.25),
                ],
            ),
        ]
        for tag, segs in pieces:
            ok, _ = try_tracks(tag, "Net-(C31-Pad2)", segs)
            if ok:
                kept.append(tag)

    # VHF/UHF-OUT: L13.2(151.787,56) to C34.2(152.5,59.325) to existing trunk
    # Existing stub to C33 at (149,60.98). Trunk at y=62.34 to (152.46,62.34)
    def mut_vout(board):
        fcu = board.GetLayerID("F.Cu")
        n = "VHF{slash}UHF-OUT"
        # L13.2 up to C34.2 with neck, stay east of C34 GND pad1 at (152.5,60.875)
        # C34.2 is south pad at 59.325; approach from south/east
        add_track(board, n, fcu, 151.787, 56.000, 153.200, 56.000, 0.30)
        add_track(board, n, fcu, 153.200, 56.000, 153.200, 59.325, 0.30)
        add_track(board, n, fcu, 153.200, 59.325, 152.500, 59.325, 0.30)
        # continue north-east around C34 GND to trunk
        add_track(board, n, fcu, 153.200, 59.325, 153.200, 62.340, 1.20)
        add_track(board, n, fcu, 153.200, 62.340, 152.460, 62.340, 1.20)

    ok, _ = keep("vout_l13_c34", mut_vout)
    if ok:
        kept.append("vout_l13_c34")
    return kept


def route_sh4_incremental():
    kept = []
    # C20: U2.9(138.662,104.43) east along y=105.5 (between PA match and south caps)
    def mut_c20a(board):
        fcu = board.GetLayerID("F.Cu")
        n = "Net-(C20-Pad2)"
        add_track(board, n, fcu, 138.662, 104.430, 138.662, 105.500, 0.30)
        add_track(board, n, fcu, 138.662, 105.500, 146.150, 105.500, 0.72)
        add_track(board, n, fcu, 146.150, 105.500, 146.150, 106.680, 0.30)

    ok, _ = keep("c20_u2_c20", mut_c20a)
    if ok:
        kept.append("c20_u2_c20")

    def mut_c20b(board):
        fcu = board.GetLayerID("F.Cu")
        n = "Net-(C20-Pad2)"
        add_track(board, n, fcu, 146.150, 106.680, 150.150, 106.680, 0.72)

    ok, _ = keep("c20_c21", mut_c20b)
    if ok:
        kept.append("c20_c21")

    def mut_c20c(board):
        # L7.2 at (150.7,94.1) — go east of L7 then north; avoid L7 body
        fcu = board.GetLayerID("F.Cu")
        n = "Net-(C20-Pad2)"
        add_track(board, n, fcu, 150.150, 106.680, 152.200, 106.680, 0.72)
        add_track(board, n, fcu, 152.200, 106.680, 152.200, 94.100, 0.72)
        add_track(board, n, fcu, 152.200, 94.100, 150.700, 94.100, 0.30)

    ok, _ = keep("c20_l7", mut_c20c)
    if ok:
        kept.append("c20_l7")

    def mut_c20d(board):
        # L8.1 (128.2,107.165) — west along y=105.5 then north
        fcu = board.GetLayerID("F.Cu")
        n = "Net-(C20-Pad2)"
        add_track(board, n, fcu, 138.662, 105.500, 128.200, 105.500, 0.72)
        add_track(board, n, fcu, 128.200, 105.500, 128.200, 107.165, 0.30)

    ok, _ = keep("c20_l8", mut_c20d)
    if ok:
        kept.append("c20_l8")

    # C24: L8.2(128.2,106.195) to L9.1(134.015,91.5) — go WEST of PA_VHF_IN then south
    def mut_c24a(board):
        fcu = board.GetLayerID("F.Cu")
        n = "Net-(C24-Pad2)"
        # west first to x=126.5 (clear of PA_VHF_IN at x=128 and C15/C17)
        add_track(board, n, fcu, 128.200, 106.195, 126.500, 106.195, 0.30)
        add_track(board, n, fcu, 126.500, 106.195, 126.500, 91.500, 0.72)
        add_track(board, n, fcu, 126.500, 91.500, 134.015, 91.500, 0.72)

    ok, _ = keep("c24_l8_l9", mut_c24a)
    if ok:
        kept.append("c24_l8_l9")

    def mut_c24b(board):
        fcu = board.GetLayerID("F.Cu")
        n = "Net-(C24-Pad2)"
        add_track(board, n, fcu, 134.015, 91.500, 142.000, 91.500, 0.72)
        add_track(board, n, fcu, 142.000, 91.500, 142.000, 91.787, 0.30)

    ok, _ = keep("c24_l10", mut_c24b)
    if ok:
        kept.append("c24_l10")

    def mut_c24c(board):
        # C24.2 (144.15,113.68) — east then south along x=148 (east of U2)
        fcu = board.GetLayerID("F.Cu")
        n = "Net-(C24-Pad2)"
        add_track(board, n, fcu, 142.000, 91.500, 148.000, 91.500, 0.72)
        add_track(board, n, fcu, 148.000, 91.500, 148.000, 113.680, 0.72)
        add_track(board, n, fcu, 148.000, 113.680, 144.150, 113.680, 0.30)

    ok, _ = keep("c24_cap", mut_c24c)
    if ok:
        kept.append("c24_cap")
    return kept


def fence_one_by_one():
    kept = []
    board = LoadBoard()
    fcu = board.GetLayerID("F.Cu")
    rf_keys = ("RF", "VHF", "UHF", "PA_", "antenna")
    trunks = []
    for t in board.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T or t.GetLayer() != fcu:
            continue
        if abs(to_mm(t.GetWidth()) - 1.20) > 0.05:
            continue
        net = t.GetNetname()
        if not any(k in net for k in rf_keys):
            continue
        a, b = t.GetStart(), t.GetEnd()
        x0, y0, x1, y1 = to_mm(a.x), to_mm(a.y), to_mm(b.x), to_mm(b.y)
        if in_can((x0 + x1) / 2, (y0 + y1) / 2) != "SH1":
            continue
        trunks.append((net, x0, y0, x1, y1))

    gnd = [
        (to_mm(t.GetPosition().x), to_mm(t.GetPosition().y))
        for t in board.GetTracks()
        if t.Type() == pcbnew.PCB_VIA_T and t.GetNetname() == "GND"
    ]

    cands = []
    for net, x0, y0, x1, y1 in trunks:
        L = hypot(x0, y0, x1, y1)
        if L < 2.0:
            continue
        dx, dy = (x1 - x0) / L, (y1 - y0) / L
        px, py = -dy, dx
        n = max(1, int(L / 2.8))
        for i in range(n + 1):
            t = i / n
            cx, cy = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            for s in (-1.0, 1.0):
                fx, fy = cx + s * 1.60 * px, cy + s * 1.60 * py
                if in_can(fx, fy) != "SH1":
                    continue
                cands.append((fx, fy))

    # unique
    uniq = []
    for fx, fy in cands:
        if any(hypot(fx, fy, ux, uy) < 2.5 for ux, uy in uniq + gnd):
            continue
        # RF clearance
        bad = False
        for net, x0, y0, x1, y1 in trunks:
            if seg_dist(fx, fy, x0, y0, x1, y1) < 0.6 + VIA_R + 0.60:
                bad = True
                break
        if bad:
            continue
        uniq.append((fx, fy))

    log(f"  fence candidates {len(uniq)}")
    for i, (fx, fy) in enumerate(uniq[:40]):

        def mut(board, x=fx, y=fy):
            add_via(board, "GND", x, y)

        ok, _ = keep(f"fence_{i}", mut)
        if ok:
            kept.append((fx, fy))
            gnd.append((fx, fy))
    return kept


def plot_cans():
    from PIL import Image, ImageDraw

    board = LoadBoard()
    fcu = board.GetLayerID("F.Cu")
    SCALE, MARGIN = 18, 3.0
    BG, CAN_OUTLINE = (18, 18, 22), (180, 180, 100)

    def net_color(net):
        if not net:
            return (80, 80, 80)
        if net == "GND":
            return (60, 60, 60)
        if net.startswith("+") or net.startswith("VR_"):
            return (220, 60, 60)
        if "Pad2" in net and any(f"Net-(C{n}-" in net for n in (1, 3, 6, 10, 15, 17, 20, 24, 26, 29, 31)):
            return (240, 160, 40)
        if any(k in net for k in ("RF", "VHF", "UHF", "PA_", "antenna", "Att", "RFC")):
            return (40, 200, 80)
        return (80, 140, 220)

    segs = []
    for t in board.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T or t.GetLayer() != fcu:
            continue
        a, b = t.GetStart(), t.GetEnd()
        segs.append((to_mm(a.x), to_mm(a.y), to_mm(b.x), to_mm(b.y), to_mm(t.GetWidth()), t.GetNetname()))
    vias = [
        (to_mm(t.GetPosition().x), to_mm(t.GetPosition().y), to_mm(t.GetWidth()), t.GetNetname())
        for t in board.GetTracks()
        if t.Type() == pcbnew.PCB_VIA_T
    ]
    pads = []
    for fp in board.GetFootprints():
        for p in fp.Pads():
            pads.append(
                (
                    to_mm(p.GetPosition().x),
                    to_mm(p.GetPosition().y),
                    to_mm(p.GetSize().x),
                    to_mm(p.GetSize().y),
                    p.GetNetname(),
                )
            )

    def in_box(x, y, xmin, xmax, ymin, ymax, pad=2.0):
        return xmin - pad <= x <= xmax + pad and ymin - pad <= y <= ymax + pad

    def mm_to_px(x, y, xmin, ymin):
        return int((x - xmin) * SCALE), int((y - ymin) * SCALE)

    written = []
    for name, (cx, cy) in CANS.items():
        xmin, xmax = cx - HALF - MARGIN, cx + HALF + MARGIN
        ymin, ymax = cy - HALF - MARGIN, cy + HALF + MARGIN
        W = int((xmax - xmin) * SCALE) + 1
        H = int((ymax - ymin) * SCALE) + 1
        img = Image.new("RGB", (W, H), BG)
        draw = ImageDraw.Draw(img)
        x0, y0 = mm_to_px(cx - HALF, cy - HALF, xmin, ymin)
        x1, y1 = mm_to_px(cx + HALF, cy + HALF, xmin, ymin)
        draw.rectangle([x0, y0, x1, y1], outline=CAN_OUTLINE, width=2)
        for wx, wy, sx, sy, net in pads:
            if not in_box(wx, wy, xmin, xmax, ymin, ymax):
                continue
            hw, hh = sx / 2 * SCALE, sy / 2 * SCALE
            px, py = mm_to_px(wx, wy, xmin, ymin)
            draw.rectangle([px - hw, py - hh, px + hw, py + hh], fill=net_color(net))
        for vx, vy, sz, net in vias:
            if not in_box(vx, vy, xmin, xmax, ymin, ymax):
                continue
            px, py = mm_to_px(vx, vy, xmin, ymin)
            r = max(2, sz / 2 * SCALE)
            draw.ellipse([px - r, py - r, px + r, py + r], outline=(200, 200, 200), width=1)
        for x0s, y0s, x1s, y1s, w, net in segs:
            if not (
                in_box(x0s, y0s, xmin, xmax, ymin, ymax)
                or in_box(x1s, y1s, xmin, xmax, ymin, ymax)
                or (
                    min(x0s, x1s) <= xmax
                    and max(x0s, x1s) >= xmin
                    and min(y0s, y1s) <= ymax
                    and max(y0s, y1s) >= ymin
                )
            ):
                continue
            draw.line(
                [mm_to_px(x0s, y0s, xmin, ymin), mm_to_px(x1s, y1s, xmin, ymin)],
                fill=net_color(net),
                width=max(1, int(w * SCALE)),
            )
        draw.text((8, 8), f"{name} F.Cu  center=({cx:.1f},{cy:.1f})", fill=(240, 240, 240))
        draw.text((8, 24), "green=RF  orange=PA_MATCH  blue=ctrl  red=pwr", fill=(160, 160, 160))
        out = IMG / f"can_{name}_FCu.png"
        img.save(out)
        written.append(str(out))
        log(f"  wrote {out}")
    return written


def main():
    shutil.copy2(PRO, PRO_BAK)
    snap_save()
    d0, c0 = drc("base")
    log("base", {k: c0.get(k, 0) for k in ("shorting_items", "unconnected_items", "clearance", "track_width")})
    assert c0.get("shorting_items", 0) == 0

    log("1) SPI_MISO vias")
    fix_spi_miso_vias()

    log("2) SH1 filter incremental")
    k1 = route_sh1_filter_incremental()
    log("  kept", k1)

    log("3) SH4 match incremental")
    k2 = route_sh4_incremental()
    log("  kept", k2)

    log("4) fences one-by-one")
    kf = fence_one_by_one()
    log(f"  fences kept={len(kf)}")

    log("5) final DRC refill")
    b = LoadBoard()
    refill(b)
    save(b)
    df, cf = drc("final", refill=True)
    if cf.get("shorting_items", 0) > 0:
        log("FINAL SHORTS — snap restore")
        snap_restore()
        b = LoadBoard()
        refill(b)
        save(b)
        df, cf = drc("final2", refill=True)

    by = unconnected_by_net(df)
    sig = [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")]
    log("FINAL", {k: cf.get(k, 0) for k in ("shorting_items", "unconnected_items", "clearance", "track_width")})
    log("signal unconnected:")
    for n, c in sig:
        log(f"  {c:4d}  {n}")
    log(f"GND={by.get('GND',0)} +3V3={by.get('+3V3',0)}")

    plots = plot_cans()
    json.dump(
        {
            "base": dict(c0),
            "final": dict(cf),
            "sh1": k1,
            "sh4": k2,
            "fences": len(kf),
            "sig": sig,
            "gnd": by.get("GND", 0),
            "p3v3": by.get("+3V3", 0),
            "plots": plots,
        },
        open(WORK / "report.json", "w"),
        indent=2,
    )
    log("done")


if __name__ == "__main__":
    main()
