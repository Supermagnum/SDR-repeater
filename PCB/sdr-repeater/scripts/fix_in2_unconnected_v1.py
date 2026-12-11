#!/usr/bin/env python3
"""layout-v1: In2 GND under RF outside cans; route signal/RF unconnected; widen; fences.

Keep shorting_items=0 (snapshot rollback). Restore .kicad_pro after pcbnew save.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import uuid
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

os.environ.setdefault("WX_LOG_LEVEL", "0")

import pcbnew

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
PRO = ROOT / "sdr-repeater.kicad_pro"
REPO = ROOT.parents[1]
WORK = Path("/tmp/sdr-in2-unc")
WORK.mkdir(parents=True, exist_ok=True)
PRO_BAK = WORK / "sdr-repeater.kicad_pro.clean"
SNAP = WORK / "snap.kicad_pcb"
IMG = REPO / "docs" / "img" / "layout"

CANS = {
    "SH1": (141.07, 51.92),
    "SH2": (94.32, 51.92),
    "SH3": (95.07, 104.68),
    "SH4": (141.20, 104.68),
}
HALF = 22.185
CORR_W = 2.9  # mm corridor width
CORR_H = CORR_W / 2.0

VIA_SIZE = 0.45
VIA_DRILL = 0.20
VIA_R = VIA_SIZE / 2

# Outside-can RF reference corridors on In2 (axis-aligned strips)
# RF_IN alley ~y=78.5; vertical stubs at x=122.62 and x=113
# PA_UHF_IN In3 at x=97 between SH2 top and SH3 bottom
IN2_CORRIDORS = [
    # name, (x0,y0,x1,y1)
    ("RF_IN_H", (111.5, 78.5 - CORR_H, 124.1, 78.5 + CORR_H)),
    ("RF_IN_V_E", (122.62 - CORR_H, 73.5, 122.62 + CORR_H, 78.5 + CORR_H)),
    ("RF_IN_V_W", (113.0 - CORR_H, 78.5 - CORR_H, 113.0 + CORR_H, 83.5)),
    ("PA_UHF_IN_GAP", (97.0 - CORR_H, 74.0, 97.0 + CORR_H, 82.6)),
    # full PA_UHF_IN In3 vertical outside lateral can walls is still under
    # board In2 can pours inside SH2/SH3; extend strip slightly past gap
    ("PA_UHF_IN_STRIP", (97.0 - CORR_H, 52.0, 97.0 + CORR_H, 111.6)),
]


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
    cmd = [
        "kicad-cli",
        "pcb",
        "drc",
        "--format",
        "json",
        "--severity-all",
        "--output",
        str(out),
        str(PCB),
    ]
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


def in_can(x, y, margin=0.0):
    for name, (cx, cy) in CANS.items():
        if abs(x - cx) <= HALF + margin and abs(y - cy) <= HALF + margin:
            return name
    return None


def in_corridor(x, y, inflate=0.0):
    for name, (x0, y0, x1, y1) in IN2_CORRIDORS:
        if x0 - inflate <= x <= x1 + inflate and y0 - inflate <= y <= y1 + inflate:
            return name
    return None


def seg_hits_corridor(x0, y0, x1, y1, inflate=0.15):
    # sample along segment
    n = max(2, int(hypot(x0, y0, x1, y1) / 0.4) + 1)
    for i in range(n + 1):
        t = i / n
        x = x0 + (x1 - x0) * t
        y = y0 + (y1 - y0) * t
        if in_corridor(x, y, inflate=inflate):
            return True
    return False


def net_item(board, name):
    return board.GetNetInfo().GetNetItem(name)


def add_track(board, netname, layer, x0, y0, x1, y1, width):
    if hypot(x0, y0, x1, y1) < 1e-4:
        return None
    t = pcbnew.PCB_TRACK(board)
    t.SetNet(net_item(board, netname))
    t.SetLayer(layer)
    t.SetWidth(mm(width))
    t.SetStart(V(x0, y0))
    t.SetEnd(V(x1, y1))
    board.Add(t)
    return t


def add_via(board, netname, x, y, size=VIA_SIZE, drill=VIA_DRILL):
    v = pcbnew.PCB_VIA(board)
    v.SetNet(net_item(board, netname))
    v.SetPosition(V(x, y))
    v.SetWidth(mm(size))
    v.SetDrill(mm(drill))
    try:
        v.SetViaType(pcbnew.VIATYPE_THROUGH)
    except Exception:
        pass
    board.Add(v)
    return v


def add_zone_rect(board, netname, layer, x0, y0, x1, y1, priority, name, clearance=0.2):
    z = pcbnew.ZONE(board)
    z.SetNet(net_item(board, netname))
    z.SetLayer(layer)
    z.SetAssignedPriority(priority)
    z.SetLocalClearance(mm(clearance))
    z.SetMinThickness(mm(0.2))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
    z.SetZoneName(name)
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        z.AppendCorner(V(x, y), -1)
    board.Add(z)
    return z


def delete_named_zones(board, prefix):
    doomed = []
    for z in board.Zones():
        try:
            n = z.GetZoneName() or ""
        except Exception:
            n = ""
        if n.startswith(prefix):
            doomed.append(z)
    for z in doomed:
        board.Remove(z)
    return len(doomed)


def refill(board):
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())


def shorts(c):
    return c.get("shorting_items", 0)


def keep_if_better(tag, mutate_fn):
    """mutate_fn(board)->None; refill+save+drc; rollback if shorts rise."""
    snap_save()
    board = LoadBoard()
    mutate_fn(board)
    refill(board)
    save(board)
    d, c = drc(tag)
    if shorts(c) > 0:
        log(f"  REVERT {tag}: shorts={shorts(c)}")
        for v in d["violations"]:
            if v["type"] == "shorting_items":
                log("   ", [it.get("description") for it in v.get("items", [])])
        snap_restore()
        return False, None, None
    log(f"  KEEP {tag}: shorts=0 unc={c['unconnected_items']} clr={c.get('clearance',0)}")
    snap_save()
    return True, d, c


def unconnected_by_net(d):
    by = Counter()
    for u in d["unconnected_items"]:
        nets = set()
        for it in u.get("items") or []:
            m = re.search(r"\[([^\]]+)\]", it.get("description", ""))
            if m:
                nets.add(m.group(1))
        if not nets:
            by["UNKNOWN"] += 1
        else:
            for n in nets:
                by[n] += 1
    return by


# ---------------------------------------------------------------------------
# Step 1: move control out of In2 corridors, pour In2 GND, ensure In4
# ---------------------------------------------------------------------------


def step_in2_gnd():
    def mut(board):
        in2 = board.GetLayerID("In2.Cu")
        in3 = board.GetLayerID("In3.Cu")
        moved = 0
        for t in list(board.GetTracks()):
            if t.Type() == pcbnew.PCB_VIA_T:
                continue
            if t.GetLayer() != in2:
                continue
            a, b = t.GetStart(), t.GetEnd()
            x0, y0 = to_mm(a.x), to_mm(a.y)
            x1, y1 = to_mm(b.x), to_mm(b.y)
            if not seg_hits_corridor(x0, y0, x1, y1, inflate=0.2):
                continue
            # Move off In2 reference strip → In3
            t.SetLayer(in3)
            moved += 1
        log(f"  moved {moved} In2 tracks → In3 (corridor)")

        delete_named_zones(board, "IN2_RFREF_")
        for name, (x0, y0, x1, y1) in IN2_CORRIDORS:
            add_zone_rect(
                board,
                "GND",
                in2,
                x0,
                y0,
                x1,
                y1,
                priority=5,
                name=f"IN2_RFREF_{name}",
                clearance=0.2,
            )
            log(f"  In2 GND zone {name} ({x0:.2f},{y0:.2f})-({x1:.2f},{y1:.2f})")

        # In4: board-wide GND already exists. Add higher-priority strip under
        # PA_UHF_IN stripline so conflicting pours cannot starve it.
        in4 = board.GetLayerID("In4.Cu")
        delete_named_zones(board, "IN4_PA_UHF_IN_")
        add_zone_rect(
            board,
            "GND",
            in4,
            97.0 - CORR_H,
            50.5,
            97.0 + CORR_H,
            112.0,
            priority=5,
            name="IN4_PA_UHF_IN_STRIP",
            clearance=0.2,
        )
        # also cover jog toward C1 via
        add_zone_rect(
            board,
            "GND",
            in4,
            87.5,
            50.5,
            97.0 + CORR_H,
            52.5 + CORR_H,
            priority=5,
            name="IN4_PA_UHF_IN_JOG",
            clearance=0.2,
        )
        log("  In4 GND priority strips under PA_UHF_IN")

    return keep_if_better("in2_gnd", mut)


# ---------------------------------------------------------------------------
# Step 2: SH1 filter nets + VHF/UHF-OUT stubs
# ---------------------------------------------------------------------------


def route_polyline(board, net, layer, pts, trunk_w, neck_w=0.25, neck_len=1.5):
    """Route pts with trunk width; optional neck on first/last ≤neck_len."""
    if len(pts) < 2:
        return
    # expand into segments with necks
    segs = []
    for i in range(len(pts) - 1):
        segs.append((pts[i], pts[i + 1]))
    # neck first segment
    (x0, y0), (x1, y1) = segs[0]
    L = hypot(x0, y0, x1, y1)
    if L > neck_len + 0.05:
        t = neck_len / L
        xm, ym = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
        add_track(board, net, layer, x0, y0, xm, ym, neck_w)
        segs[0] = ((xm, ym), (x1, y1))
    # neck last
    (x0, y0), (x1, y1) = segs[-1]
    L = hypot(x0, y0, x1, y1)
    if L > neck_len + 0.05:
        t = (L - neck_len) / L
        xm, ym = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
        segs[-1] = ((x0, y0), (xm, ym))
        add_track(board, net, layer, xm, ym, x1, y1, neck_w)
    for (a, b) in segs:
        add_track(board, net, layer, a[0], a[1], b[0], b[1], trunk_w)


def step_sh1_filter():
    def mut(board):
        fcu = board.GetLayerID("F.Cu")
        # Net-(C29-Pad2): L11.2 - C29.2 - C31.1 - L12.1 (C30 remote deferred)
        # Path: L11.2(121.21,58) → (121.21,55) → (124.5,55) → C29.2 area,
        # then east to C31.1(142.73,55) → L12.1(146,55.79)
        n29 = "Net-(C29-Pad2)"
        # clear any existing (none expected)
        for t in list(board.GetTracks()):
            if t.GetNetname() == n29:
                board.Remove(t)
        route_polyline(
            board,
            n29,
            fcu,
            [
                (121.213, 58.000),
                (121.213, 55.000),
                (124.500, 55.000),
                (124.500, 52.775),
            ],
            0.72,
            neck_w=0.30,
            neck_len=1.2,
        )
        route_polyline(
            board,
            n29,
            fcu,
            [
                (124.500, 55.000),
                (142.725, 55.000),
            ],
            0.72,
            neck_w=0.30,
            neck_len=1.0,
        )
        route_polyline(
            board,
            n29,
            fcu,
            [
                (142.725, 55.000),
                (146.000, 55.000),
                (146.000, 55.788),
            ],
            0.72,
            neck_w=0.30,
            neck_len=0.8,
        )

        n31 = "Net-(C31-Pad2)"
        for t in list(board.GetTracks()):
            if t.GetNetname() == n31:
                board.Remove(t)
        # L12.2(146,54.21) - C31.2(144.28,55) - C32.2(149.28,52.5) - C33.1(149,59.43) - L13.1(150.21,56)
        route_polyline(
            board,
            n31,
            fcu,
            [
                (146.000, 54.212),
                (146.000, 55.000),
                (144.275, 55.000),
            ],
            0.72,
            neck_w=0.30,
            neck_len=0.8,
        )
        route_polyline(
            board,
            n31,
            fcu,
            [
                (146.000, 55.000),
                (149.275, 55.000),
                (149.275, 52.500),
            ],
            0.72,
            neck_w=0.30,
            neck_len=0.8,
        )
        route_polyline(
            board,
            n31,
            fcu,
            [
                (149.275, 55.000),
                (149.000, 55.000),
                (149.000, 59.425),
            ],
            0.72,
            neck_w=0.30,
            neck_len=1.0,
        )
        route_polyline(
            board,
            n31,
            fcu,
            [
                (149.000, 56.000),
                (150.213, 56.000),
            ],
            0.72,
            neck_w=0.30,
            neck_len=0.6,
        )

        # VHF/UHF-OUT: L13.2(151.79,56) → C34.2(152.5,59.33) → trunk (152.46,62.34)
        nout = "VHF{slash}UHF-OUT"
        # add stubs without ripping existing trunk
        route_polyline(
            board,
            nout,
            fcu,
            [
                (151.787, 56.000),
                (152.500, 56.000),
                (152.500, 59.325),
            ],
            1.20,
            neck_w=0.30,
            neck_len=1.0,
        )
        route_polyline(
            board,
            nout,
            fcu,
            [
                (152.500, 59.325),
                (152.500, 62.340),
                (152.460, 62.340),
            ],
            1.20,
            neck_w=0.30,
            neck_len=0.5,
        )
        log("  SH1 filter + VHF/UHF-OUT stubs routed")

    return keep_if_better("sh1_filter", mut)


# ---------------------------------------------------------------------------
# Step 3: SH4 PA_MATCH C20 / C24
# ---------------------------------------------------------------------------


def step_sh4_match():
    def mut(board):
        fcu = board.GetLayerID("F.Cu")
        n20 = "Net-(C20-Pad2)"
        for t in list(board.GetTracks()):
            if t.GetNetname() == n20:
                board.Remove(t)
        # U2.9(138.66,104.43) - east/south toward C20(146.15,106.68), C21(150.15,106.68),
        # L7.2(150.70,94.10), L8.1(128.20,107.17)
        # Trunk along y=106.68 from L8 to C21, stub to U2 and L7
        route_polyline(
            board,
            n20,
            fcu,
            [
                (138.662, 104.430),
                (138.662, 106.680),
                (146.150, 106.680),
            ],
            0.72,
            neck_w=0.30,
            neck_len=1.2,
        )
        route_polyline(
            board,
            n20,
            fcu,
            [
                (146.150, 106.680),
                (150.150, 106.680),
            ],
            0.72,
            neck_w=0.30,
            neck_len=0.5,
        )
        route_polyline(
            board,
            n20,
            fcu,
            [
                (150.150, 106.680),
                (150.700, 106.680),
                (150.700, 94.100),
            ],
            0.72,
            neck_w=0.30,
            neck_len=1.5,
        )
        route_polyline(
            board,
            n20,
            fcu,
            [
                (138.662, 106.680),
                (128.200, 106.680),
                (128.200, 107.165),
            ],
            0.72,
            neck_w=0.30,
            neck_len=0.8,
        )

        n24 = "Net-(C24-Pad2)"
        for t in list(board.GetTracks()):
            if t.GetNetname() == n24:
                board.Remove(t)
        # L8.2(128.20,106.20) - L9.1(134.02,91.50) - L10.1(142.00,91.79) - C24.2(144.15,113.68)
        route_polyline(
            board,
            n24,
            fcu,
            [
                (128.200, 106.195),
                (128.200, 104.000),
                (134.015, 104.000),
                (134.015, 91.500),
            ],
            0.72,
            neck_w=0.30,
            neck_len=1.2,
        )
        route_polyline(
            board,
            n24,
            fcu,
            [
                (134.015, 91.500),
                (142.000, 91.500),
                (142.000, 91.787),
            ],
            0.72,
            neck_w=0.30,
            neck_len=0.5,
        )
        # C24 is south — go east then south along free corridor east of U2
        route_polyline(
            board,
            n24,
            fcu,
            [
                (142.000, 91.500),
                (144.150, 91.500),
                (144.150, 113.680),
            ],
            0.72,
            neck_w=0.30,
            neck_len=1.5,
        )
        log("  SH4 PA_MATCH C20/C24 routed")

    return keep_if_better("sh4_match", mut)


# ---------------------------------------------------------------------------
# Step 4: widen RF-antenna to 1.20 mm
# ---------------------------------------------------------------------------


def step_widen_rf_antenna():
    def mut(board):
        fcu = board.GetLayerID("F.Cu")
        net = "RF-antenna"
        # Existing path U3.6(154.46,67.67) → (155.87,69.08) → (155.87,71.50) →
        # (162,76.5) → (164.37,77.58) → (164.79,78) → J1(166.2,78)
        for t in list(board.GetTracks()):
            if t.GetNetname() == net and t.Type() != pcbnew.PCB_VIA_T:
                board.Remove(t)
        pts = [
            (154.460, 67.665),
            (155.870, 67.665),
            (155.870, 71.500),
            (162.000, 76.500),
            (164.400, 78.000),
            (166.200, 78.000),
        ]
        route_polyline(board, net, fcu, pts, 1.20, neck_w=0.30, neck_len=1.8)
        log("  RF-antenna widened to 1.20 mm")

    return keep_if_better("widen_rf_ant", mut)


# ---------------------------------------------------------------------------
# Step 5: via fences along 1.20 mm RF in SH1
# ---------------------------------------------------------------------------


def seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return hypot(px, py, x1, y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
    return hypot(px, py, x1 + t * dx, y1 + t * dy)


def step_via_fences():
    def mut(board):
        fcu = board.GetLayerID("F.Cu")
        # Collect 1.20 mm RF trunks in SH1
        rf_keys = ("RF", "VHF", "UHF", "PA_", "antenna", "Att")
        trunks = []
        for t in board.GetTracks():
            if t.Type() == pcbnew.PCB_VIA_T:
                continue
            if t.GetLayer() != fcu:
                continue
            w = to_mm(t.GetWidth())
            if abs(w - 1.20) > 0.05:
                continue
            net = t.GetNetname()
            if not any(k in net for k in rf_keys):
                continue
            a, b = t.GetStart(), t.GetEnd()
            x0, y0 = to_mm(a.x), to_mm(a.y)
            x1, y1 = to_mm(b.x), to_mm(b.y)
            mid = ((x0 + x1) / 2, (y0 + y1) / 2)
            if in_can(*mid) != "SH1":
                continue
            trunks.append((net, x0, y0, x1, y1, w))

        # Existing GND vias
        gnd_vias = []
        for t in board.GetTracks():
            if t.Type() != pcbnew.PCB_VIA_T:
                continue
            if t.GetNetname() != "GND":
                continue
            gnd_vias.append((to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)))

        # Candidate fence sites: both sides, pitch 2.8 mm
        pitch = 2.8
        offset = 1.55  # centerline clearance for RF_50 0.6 + via r
        cands = []
        for net, x0, y0, x1, y1, w in trunks:
            L = hypot(x0, y0, x1, y1)
            if L < 1.0:
                continue
            dx, dy = (x1 - x0) / L, (y1 - y0) / L
            px, py = -dy, dx  # perpendicular
            n = max(1, int(L / pitch))
            for i in range(n + 1):
                t = i / n
                cx = x0 + (x1 - x0) * t
                cy = y0 + (y1 - y0) * t
                for s in (-1, 1):
                    fx, fy = cx + s * offset * px, cy + s * offset * py
                    if in_can(fx, fy) != "SH1":
                        continue
                    cands.append((fx, fy, net))

        # Filter: not too close to existing via / RF copper
        placed = 0
        for fx, fy, net in cands:
            if any(hypot(fx, fy, vx, vy) < 2.5 for vx, vy in gnd_vias):
                continue
            # stay clear of all RF trunks
            ok = True
            for tnet, x0, y0, x1, y1, w in trunks:
                if seg_dist(fx, fy, x0, y0, x1, y1) < w / 2 + VIA_R + 0.55:
                    ok = False
                    break
            if not ok:
                continue
            # clear of other copper pads roughly
            clash = False
            for fp in board.GetFootprints():
                for p in fp.Pads():
                    if p.GetNetname() == "GND":
                        continue
                    px, py = to_mm(p.GetPosition().x), to_mm(p.GetPosition().y)
                    pr = max(to_mm(p.GetSize().x), to_mm(p.GetSize().y)) / 2
                    if hypot(fx, fy, px, py) < pr + VIA_R + 0.25:
                        clash = True
                        break
                if clash:
                    break
            if clash:
                continue
            add_via(board, "GND", fx, fy)
            gnd_vias.append((fx, fy))
            placed += 1
        log(f"  SH1 fence vias placed={placed} (candidates={len(cands)})")

    return keep_if_better("via_fence", mut)


# ---------------------------------------------------------------------------
# Step 6: easy local signal stubs (near pads only)
# ---------------------------------------------------------------------------


def step_local_signals():
    """Connect a few short local pairs that are clearly pad-adjacent."""

    def mut(board):
        fcu = board.GetLayerID("F.Cu")
        # (net, path pts, width)
        jobs = [
            # SWR / coupler-side locals near U9 top
            (
                "Net-(R11-Pad2)",
                [(141.51, 31.5), (140.49, 31.5), (140.49, 34.0)],
                0.25,
            ),
            (
                "Net-(U9-AIN1)",
                [(112.0, 35.99), (114.48, 35.99), (114.48, 36.5)],
                0.25,
            ),
            (
                "Net-(U9-AIN2)",
                [(112.0, 39.99), (113.52, 39.99), (113.52, 40.5)],
                0.25,
            ),
            # PE4312 C1 pad groups — short ties on package
            (
                "Net-(U10-C1)",
                [(87.0, 94.7425), (87.5, 94.7425)],
                0.20,
            ),
            (
                "Net-(U11-C1)",
                [(93.0625, 95.68), (93.0625, 94.7425), (94.0, 94.7425)],
                0.20,
            ),
            (
                "Net-(U10-PUP_{1})",
                [(87.5, 98.6175), (88.0, 98.6175)],
                0.20,
            ),
            (
                "Net-(U11-PUP_{1})",
                [(94.5, 98.6175), (95.0, 98.6175)],
                0.20,
            ),
        ]
        for net, pts, w in jobs:
            # skip if already has copper
            has = any(
                t.GetNetname() == net and t.Type() != pcbnew.PCB_VIA_T
                for t in board.GetTracks()
            )
            if has:
                continue
            for i in range(len(pts) - 1):
                add_track(
                    board,
                    net,
                    fcu,
                    pts[i][0],
                    pts[i][1],
                    pts[i + 1][0],
                    pts[i + 1][1],
                    w,
                )
            log(f"  local {net}")

    return keep_if_better("local_signals", mut)


# ---------------------------------------------------------------------------
# Plots
# ---------------------------------------------------------------------------


def plot_cans():
    from PIL import Image, ImageDraw

    board = LoadBoard()
    fcu = board.GetLayerID("F.Cu")
    SCALE = 18
    MARGIN = 3.0
    BG = (18, 18, 22)
    CAN_OUTLINE = (180, 180, 100)

    def net_color(net):
        if not net:
            return (80, 80, 80)
        if net in ("GND",):
            return (60, 60, 60)
        if net.startswith("+") or net in ("VR_DIG", "VR_ANA1", "VR_ANA2", "VR_PA"):
            return (220, 60, 60)
        if "Pad2" in net and any(
            net.startswith(f"Net-(C{n}-") for n in (1, 3, 6, 10, 15, 17, 20, 24, 26)
        ):
            return (240, 160, 40)
        if any(
            k in net
            for k in (
                "RF",
                "VHF",
                "UHF",
                "PA_",
                "antenna",
                "Att",
                "RFC",
            )
        ):
            return (40, 200, 80)
        return (80, 140, 220)

    segs = []
    for t in board.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T:
            continue
        if t.GetLayer() != fcu:
            continue
        a, b = t.GetStart(), t.GetEnd()
        segs.append(
            (
                to_mm(a.x),
                to_mm(a.y),
                to_mm(b.x),
                to_mm(b.y),
                to_mm(t.GetWidth()),
                t.GetNetname(),
            )
        )
    vias = []
    for t in board.GetTracks():
        if t.Type() != pcbnew.PCB_VIA_T:
            continue
        vias.append(
            (
                to_mm(t.GetPosition().x),
                to_mm(t.GetPosition().y),
                to_mm(t.GetWidth()),
                t.GetNetname(),
            )
        )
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
                    fp.GetReference(),
                )
            )

    def in_box(x, y, xmin, xmax, ymin, ymax, pad=2.0):
        return xmin - pad <= x <= xmax + pad and ymin - pad <= y <= ymax + pad

    def mm_to_px(x, y, xmin, ymin):
        return int((x - xmin) * SCALE), int((y - ymin) * SCALE)

    written = []
    IMG.mkdir(parents=True, exist_ok=True)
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
        for wx, wy, sx, sy, net, ref in pads:
            if not in_box(wx, wy, xmin, xmax, ymin, ymax):
                continue
            col = net_color(net)
            hw, hh = sx / 2 * SCALE, sy / 2 * SCALE
            px, py = mm_to_px(wx, wy, xmin, ymin)
            draw.rectangle([px - hw, py - hh, px + hw, py + hh], fill=col)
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
            col = net_color(net)
            width_px = max(1, int(w * SCALE))
            p0 = mm_to_px(x0s, y0s, xmin, ymin)
            p1 = mm_to_px(x1s, y1s, xmin, ymin)
            draw.line([p0, p1], fill=col, width=width_px)
        draw.text((8, 8), f"{name} F.Cu  center=({cx:.1f},{cy:.1f})", fill=(240, 240, 240))
        draw.text((8, 24), "green=RF  orange=PA_MATCH  blue=ctrl  red=pwr", fill=(160, 160, 160))
        out = IMG / f"can_{name}_FCu.png"
        img.save(out)
        written.append(str(out))
        log(f"  wrote {out}")
    return written


def main():
    shutil.copy2(PRO, PRO_BAK)
    shutil.copy2(PCB, WORK / "baseline.kicad_pcb")
    snap_save()

    log("0) baseline DRC")
    d0, c0 = drc("baseline")
    log("  ", {k: c0.get(k, 0) for k in ("shorting_items", "unconnected_items", "clearance", "track_width")})
    if shorts(c0) != 0:
        raise SystemExit("baseline shorts != 0")

    results = {}
    log("1) In2 GND corridors + In4 strip")
    ok, d, c = step_in2_gnd()
    results["in2"] = ok

    log("2) SH1 filter routing")
    ok, d, c = step_sh1_filter()
    results["sh1_filter"] = ok

    log("3) SH4 PA_MATCH")
    ok, d, c = step_sh4_match()
    results["sh4_match"] = ok

    log("4) widen RF-antenna")
    ok, d, c = step_widen_rf_antenna()
    results["widen"] = ok

    log("5) SH1 via fences")
    ok, d, c = step_via_fences()
    results["fence"] = ok

    log("6) local signal stubs")
    ok, d, c = step_local_signals()
    results["local"] = ok

    log("7) final refill DRC")
    board = LoadBoard()
    refill(board)
    save(board)
    df, cf = drc("final", refill=True)
    if shorts(cf) > 0:
        log("FINAL SHORTS — restoring last snap")
        snap_restore()
        board = LoadBoard()
        refill(board)
        save(board)
        df, cf = drc("final_restored", refill=True)

    by = unconnected_by_net(df)
    sig = [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")]
    log("FINAL", {k: cf.get(k, 0) for k in ("shorting_items", "unconnected_items", "clearance", "track_width", "solder_mask_bridge")})
    log("unconnected excl GND/+3V3:")
    for n, c in sig:
        log(f"  {c:4d}  {n}")
    log(f"GND={by.get('GND',0)} +3V3={by.get('+3V3',0)}")

    log("8) plots")
    plots = plot_cans()

    report = {
        "baseline": dict(c0),
        "final": dict(cf),
        "results": results,
        "unconnected_signal": sig,
        "unconnected_gnd": by.get("GND", 0),
        "unconnected_3v3": by.get("+3V3", 0),
        "plots": plots,
    }
    json.dump(report, open(WORK / "report.json", "w"), indent=2)
    log("done", results)


if __name__ == "__main__":
    main()
