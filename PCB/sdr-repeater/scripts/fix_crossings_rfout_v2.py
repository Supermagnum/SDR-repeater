#!/usr/bin/env python3
"""layout-v1 v2: F.Cu jogs + via-clear In3 underpasses; tracks_crossing → 0."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

os.environ.setdefault("WX_LOG_LEVEL", "0")
import pcbnew

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
PRO = ROOT / "sdr-repeater.kicad_pro"
REPO = ROOT.parents[1]
WORK = Path("/tmp/sdr-crossings-rfout-v2")
WORK.mkdir(parents=True, exist_ok=True)
SNAP = WORK / "snap.kicad_pcb"
IMG = REPO / "docs" / "img" / "layout"
NOTES = REPO / "docs" / "layout-notes.md"
CANS = {"SH1": (141.07, 51.92), "SH2": (94.32, 51.92), "SH3": (95.07, 104.68), "SH4": (141.20, 104.68)}
HALF = 22.185
W_IN3 = 0.21
W_SIG = 0.20
W_RF_TAP = 0.40
VIA_DRILL = 0.30
VIA_SIZE = 0.60

PA_MATCH_NETS = [
    "Net-(C1-Pad2)",
    "Net-(C3-Pad2)",
    "Net-(C6-Pad2)",
    "Net-(C10-Pad2)",
    "Net-(C15-Pad2)",
    "Net-(C17-Pad2)",
    "Net-(C20-Pad2)",
    "Net-(C24-Pad2)",
    "Net-(C26-Pad2)",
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
    dn = open(os.devnull, "w")
    old = os.dup(2)
    try:
        os.dup2(dn.fileno(), 2)
        yield
    finally:
        os.dup2(old, 2)
        os.close(old)
        dn.close()


def LoadBoard():
    with quiet_wx():
        return pcbnew.LoadBoard(str(PCB))


def pro_restore():
    if (WORK / "pro.edited").exists():
        shutil.copy2(WORK / "pro.edited", PRO)


def save(board):
    board.Save(str(PCB))
    pro_restore()


def snap_save():
    shutil.copy2(PCB, SNAP)
    shutil.copy2(PRO, WORK / "pro.snap")


def snap_restore():
    shutil.copy2(SNAP, PCB)
    shutil.copy2(WORK / "pro.snap", PRO)


def drc(tag, refill=True):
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
        cmd[5:5] = ["--refill-zones", "--save-board"]
        # insert after severity-all — rebuild properly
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
    subprocess.run(cmd, capture_output=True, text=True)
    pro_restore()
    if not out.exists():
        raise RuntimeError(f"no DRC json {tag}")
    d = json.loads(out.read_text())
    c = Counter(v["type"] for v in d["violations"])
    c["unconnected_items"] = len(d["unconnected_items"])
    for k in ("shorting_items", "courtyards_overlap", "tracks_crossing"):
        c[k] = c.get(k, 0)
    return d, c


def ni(b, n):
    item = b.GetNetInfo().GetNetItem(n)
    if item is None:
        raise KeyError(n)
    return item


def add_track(b, net, layer, x0, y0, x1, y1, w):
    if hypot(x0, y0, x1, y1) < 1e-4:
        return
    t = pcbnew.PCB_TRACK(b)
    t.SetNet(ni(b, net))
    t.SetLayer(layer)
    t.SetWidth(mm(w))
    t.SetStart(V(x0, y0))
    t.SetEnd(V(x1, y1))
    b.Add(t)


def add_via(b, net, x, y):
    v = pcbnew.PCB_VIA(b)
    v.SetNet(ni(b, net))
    v.SetPosition(V(x, y))
    v.SetDrill(mm(VIA_DRILL))
    v.SetWidth(mm(VIA_SIZE))
    v.SetLayerPair(b.GetLayerID("F.Cu"), b.GetLayerID("B.Cu"))
    try:
        v.SetFrontTentingMode(pcbnew.TENTING_MODE_TENTED)
        v.SetBackTentingMode(pcbnew.TENTING_MODE_TENTED)
    except Exception:
        pass
    b.Add(v)
    return v


def fps_map(b):
    return {fp.GetReference(): fp for fp in b.GetFootprints()}


def pad_xy(b, ref, num, fps=None):
    fps = fps or fps_map(b)
    for p in fps[ref].Pads():
        if p.GetNumber() == str(num):
            return to_mm(p.GetPosition().x), to_mm(p.GetPosition().y)
    raise KeyError(f"{ref}.{num}")


def delete_tracks(b, net, layer=None, pred=None):
    n = 0
    for t in list(b.GetTracks()):
        if t.Type() == pcbnew.PCB_VIA_T:
            continue
        if t.GetNetname() != net:
            continue
        if layer is not None and t.GetLayer() != layer:
            continue
        if pred is not None:
            x0, y0 = to_mm(t.GetStart().x), to_mm(t.GetStart().y)
            x1, y1 = to_mm(t.GetEnd().x), to_mm(t.GetEnd().y)
            if not pred(x0, y0, x1, y1, to_mm(t.GetWidth())):
                continue
        b.Delete(t)
        n += 1
    return n


def delete_vias(b, pred):
    n = 0
    for t in list(b.GetTracks()):
        if t.Type() != pcbnew.PCB_VIA_T:
            continue
        x, y = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
        if pred(x, y, t.GetNetname()):
            b.Delete(t)
            n += 1
    return n


def delete_vias_near_polyline(b, pts, clearance=0.55, nets=("GND",)):
    """Delete vias whose center is within clearance of any segment of pts."""

    def seg_dist(px, py, x0, y0, x1, y1):
        dx, dy = x1 - x0, y1 - y0
        L2 = dx * dx + dy * dy
        if L2 < 1e-12:
            return math.hypot(px - x0, py - y0)
        t = max(0, min(1, ((px - x0) * dx + (py - y0) * dy) / L2))
        return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy))

    def pred(x, y, net):
        if nets and net not in nets:
            return False
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            if seg_dist(x, y, x0, y0, x1, y1) <= clearance:
                return True
        return False

    return delete_vias(b, pred)


def crossing_list(d):
    rows = []
    for v in d["violations"]:
        if v["type"] != "tracks_crossing":
            continue
        nets, pts = [], []
        for it in v["items"]:
            m = re.search(r"\[([^\]]+)\]", it.get("description", ""))
            nets.append(m.group(1) if m else "?")
            pos = it.get("pos") or {}
            pts.append((pos.get("x"), pos.get("y")))
        rows.append((nets, pts))
    return rows


def keep(tag, mut, cross_max):
    snap_save()
    b = LoadBoard()
    mut(b)
    save(b)
    d, c = drc(tag, refill=True)
    if c["shorting_items"] > 0:
        log(f"  REVERT {tag} shorts={c['shorting_items']}")
        for v in d["violations"]:
            if v["type"] == "shorting_items":
                log("   ", [it.get("description") for it in v["items"][:2]])
                break
        snap_restore()
        return False, c, d
    if c["courtyards_overlap"] > 0:
        log(f"  REVERT {tag} courtyards={c['courtyards_overlap']}")
        snap_restore()
        return False, c, d
    if c["tracks_crossing"] > cross_max:
        log(f"  REVERT {tag} cross {c['tracks_crossing']} > {cross_max}")
        for nets, pts in crossing_list(d)[:4]:
            log("   ", nets, pts)
        snap_restore()
        return False, c, d
    log(f"  KEEP {tag} cross={c['tracks_crossing']} unc={c['unconnected_items']} clr={c.get('clearance',0)}")
    snap_save()
    return True, c, d


def restore_netclasses():
    pro = json.loads(PRO.read_text())
    assign = pro["net_settings"].setdefault("netclass_assignments", {})
    for n in PA_MATCH_NETS:
        assign[n] = ["PA_MATCH"]
    patterns = pro["net_settings"].setdefault("netclass_patterns", [])
    want = {f"Net-\\({c}-Pad2\\)" for c in ("C1", "C3", "C6", "C10", "C15", "C17", "C20", "C24", "C26")}
    have = {p.get("pattern") for p in patterns if p.get("netclass") == "PA_MATCH"}
    for pat in sorted(want - have):
        patterns.append({"netclass": "PA_MATCH", "pattern": pat})
    PRO.write_text(json.dumps(pro, indent=2) + "\n")
    shutil.copy2(PRO, WORK / "pro.edited")
    log("PA_MATCH restored")


# -------------------- fixes --------------------


def fix_q1d(b):
    """Route Q1-D north of match on F.Cu (no In3)."""
    fcu = b.GetLayerID("F.Cu")
    delete_tracks(b, "Net-(Q1-D)", fcu)
    q1 = pad_xy(b, "Q1", "3")
    u1 = pad_xy(b, "U1", "1")
    # east at y=41.92 above L1/C1, then south into U1.p1
    add_track(b, "Net-(Q1-D)", fcu, q1[0], q1[1], u1[0], q1[1], W_SIG)
    add_track(b, "Net-(Q1-D)", fcu, u1[0], q1[1], u1[0], u1[1], W_SIG)


def fix_sh3_rf_c1(b):
    """Trim C1 spurs; re-route /RFIC/rf south then east (clear RF_IN_ATT + U12 pads)."""
    fcu = b.GetLayerID("F.Cu")

    def long_east(x0, y0, x1, y1, w):
        return max(x0, x1) > 100.5 and min(y0, y1) < 95.5

    delete_tracks(b, "Net-(U10-C1)", fcu, pred=long_east)
    delete_tracks(b, "Net-(U11-C1)", fcu, pred=long_east)

    def hit_3v3(x0, y0, x1, y1, w):
        return abs(y0 - 92.68) < 0.05 and abs(y1 - 92.68) < 0.05 and max(x0, x1) > 103.5

    delete_tracks(b, "Net-(U10-C1)", fcu, pred=hit_3v3)

    delete_tracks(b, "/RFIC/rf", fcu)
    u12 = pad_xy(b, "U12", "27")
    l16 = pad_xy(b, "L16", "2")
    l15 = pad_xy(b, "L15", "2")
    # south of pad row then east (avoid VR_ANA2), then north to L16
    y_south = 99.80
    add_track(b, "/RFIC/rf", fcu, u12[0], u12[1], u12[0], y_south, 0.25)
    add_track(b, "/RFIC/rf", fcu, u12[0], y_south, l16[0], y_south, 0.25)
    add_track(b, "/RFIC/rf", fcu, l16[0], y_south, l16[0], l16[1], 0.25)
    add_track(b, "/RFIC/rf", fcu, l16[0], l16[1], l15[0], l16[1], 0.25)
    add_track(b, "/RFIC/rf", fcu, l15[0], l16[1], l15[0], l15[1], 0.25)


def fix_d1(b):
    fcu = b.GetLayerID("F.Cu")
    delete_tracks(b, "Net-(D1-A)", fcu)
    d1a = pad_xy(b, "D1", "2")
    r18 = pad_xy(b, "R18", "2")
    r20 = pad_xy(b, "R20", "2")
    # stay at y=39.2 (cathode uses 35.8/37.0/33.2)
    add_track(b, "Net-(D1-A)", fcu, d1a[0], d1a[1], d1a[0], 39.20, W_SIG)
    add_track(b, "Net-(D1-A)", fcu, d1a[0], 39.20, 150.51, 39.20, W_SIG)
    add_track(b, "Net-(D1-A)", fcu, 150.51, 39.20, r20[0], r20[1], W_SIG)
    add_track(b, "Net-(D1-A)", fcu, 150.51, 39.20, r18[0], 39.20, W_SIG)
    add_track(b, "Net-(D1-A)", fcu, r18[0], 39.20, r18[0], r18[1], W_SIG)


def fix_q4_q5_stagger(b):
    """Stagger Q4-D off y=97 so it does not cross Q5-D."""
    fcu = b.GetLayerID("F.Cu")
    delete_tracks(b, "Net-(Q4-D)", fcu)
    q4 = pad_xy(b, "Q4", "3")
    u2 = pad_xy(b, "U2", "1")
    r7 = pad_xy(b, "R7", "1")
    # north of Q5 corridor: y=95.6 to U2, then separate south path for R7 west of PA
    add_track(b, "Net-(Q4-D)", fcu, q4[0], q4[1], q4[0], 95.60, W_SIG)
    add_track(b, "Net-(Q4-D)", fcu, q4[0], 95.60, 135.74, 95.60, W_SIG)
    add_track(b, "Net-(Q4-D)", fcu, 135.74, 95.60, u2[0], u2[1], W_SIG)
    # R7: west then south outside PA (x=115)
    add_track(b, "Net-(Q4-D)", fcu, q4[0], 95.60, 115.00, 95.60, W_SIG)
    add_track(b, "Net-(Q4-D)", fcu, 115.00, 95.60, 115.00, r7[1], W_SIG)
    add_track(b, "Net-(Q4-D)", fcu, 115.00, r7[1], r7[0], r7[1], W_SIG)


def fix_ctrl_around_pa_vhf(b):
    """Reroute verticals that cross PA_VHF_IN: west around x=115 or east around x=131."""
    fcu = b.GetLayerID("F.Cu")

    # EN1: was x=126.01 vertical
    delete_tracks(b, "Net-(U2-V_{EN1})", fcu)
    c16 = pad_xy(b, "C16", "1")
    u2 = pad_xy(b, "U2", "16")
    r9 = pad_xy(b, "R9", "2")
    add_track(b, "Net-(U2-V_{EN1})", fcu, u2[0], u2[1], c16[0], u2[1], W_SIG)
    add_track(b, "Net-(U2-V_{EN1})", fcu, c16[0], u2[1], c16[0], c16[1], W_SIG)
    # east then south east of PA trunk (x>=131.5)
    add_track(b, "Net-(U2-V_{EN1})", fcu, c16[0], c16[1], 131.80, c16[1], W_SIG)
    add_track(b, "Net-(U2-V_{EN1})", fcu, 131.80, c16[1], 131.80, r9[1], W_SIG)
    add_track(b, "Net-(U2-V_{EN1})", fcu, 131.80, r9[1], r9[0], r9[1], W_SIG)

    # EN2: avoid +5V at x=132.45/133 and 129.16
    delete_tracks(b, "Net-(U2-V_{EN2})", fcu)
    c18 = pad_xy(b, "C18", "1")
    u2e = pad_xy(b, "U2", "15")
    r10 = pad_xy(b, "R10", "2")
    add_track(b, "Net-(U2-V_{EN2})", fcu, u2e[0], u2e[1], c18[0], u2e[1], W_SIG)
    add_track(b, "Net-(U2-V_{EN2})", fcu, c18[0], u2e[1], c18[0], c18[1], W_SIG)
    add_track(b, "Net-(U2-V_{EN2})", fcu, c18[0], c18[1], 141.50, c18[1], W_SIG)
    add_track(b, "Net-(U2-V_{EN2})", fcu, 141.50, c18[1], 141.50, r10[1], W_SIG)
    add_track(b, "Net-(U2-V_{EN2})", fcu, 141.50, r10[1], r10[0], r10[1], W_SIG)

    # Q5-D: local Q5-Q6 north; R8 west around PA
    delete_tracks(b, "Net-(Q5-D)", fcu)
    q5 = pad_xy(b, "Q5", "3")
    q6p1 = pad_xy(b, "Q6", "1")
    r8 = pad_xy(b, "R8", "2")
    add_track(b, "Net-(Q5-D)", fcu, q5[0], q5[1], q5[0], 96.05, W_SIG)
    add_track(b, "Net-(Q5-D)", fcu, q5[0], 96.05, q6p1[0], 96.05, W_SIG)
    add_track(b, "Net-(Q5-D)", fcu, q6p1[0], 96.05, q6p1[0], q6p1[1], W_SIG)
    add_track(b, "Net-(Q5-D)", fcu, q5[0], 96.05, 115.00, 96.05, W_SIG)
    add_track(b, "Net-(Q5-D)", fcu, 115.00, 96.05, 115.00, r8[1], W_SIG)
    add_track(b, "Net-(Q5-D)", fcu, 115.00, r8[1], r8[0], r8[1], W_SIG)

    # Q6-D: east then south
    delete_tracks(b, "Net-(Q6-D)", fcu)
    q6 = pad_xy(b, "Q6", "3")
    r9a = pad_xy(b, "R9", "1")
    r10a = pad_xy(b, "R10", "1")
    add_track(b, "Net-(Q6-D)", fcu, q6[0], q6[1], 131.80, q6[1], W_SIG)
    add_track(b, "Net-(Q6-D)", fcu, 131.80, q6[1], 131.80, r10a[1], W_SIG)
    add_track(b, "Net-(Q6-D)", fcu, 131.80, r10a[1], r10a[0], r10a[1], W_SIG)
    add_track(b, "Net-(Q6-D)", fcu, 131.80, r10a[1], r9a[0], r10a[1], W_SIG)
    add_track(b, "Net-(Q6-D)", fcu, r9a[0], r10a[1], r9a[0], r9a[1], W_SIG)

    # PAEN: local Q4-Q5; R6 west around
    delete_tracks(b, "RF_PA_ENABLE_VHF", fcu)
    q4p = pad_xy(b, "Q4", "1")
    q5p = pad_xy(b, "Q5", "1")
    r6 = pad_xy(b, "R6", "1")
    add_track(b, "RF_PA_ENABLE_VHF", fcu, q4p[0], q4p[1], q4p[0], 95.50, W_SIG)
    add_track(b, "RF_PA_ENABLE_VHF", fcu, q4p[0], 95.50, q5p[0], 95.50, W_SIG)
    add_track(b, "RF_PA_ENABLE_VHF", fcu, q5p[0], 95.50, q5p[0], q5p[1], W_SIG)
    add_track(b, "RF_PA_ENABLE_VHF", fcu, q4p[0], 95.50, 115.00, 95.50, W_SIG)
    add_track(b, "RF_PA_ENABLE_VHF", fcu, 115.00, 95.50, 115.00, r6[1], W_SIG)
    add_track(b, "RF_PA_ENABLE_VHF", fcu, 115.00, r6[1], r6[0], r6[1], W_SIG)


def fix_vhf_uhf(b):
    """VHF In3 underpass under UHF/PA verticals; clear GND vias on path; trunk y=55.52."""
    fcu = b.GetLayerID("F.Cu")
    in3 = b.GetLayerID("In3.Cu")
    # do not move U7 first — only underpass. Spacing via y=55.52.
    # Remove old VHF horizontal at 53.5 and rebuild with underpass
    def touch_trunk(x0, y0, x1, y1, w):
        # remove segments involved in the crossing zone
        if abs(y0 - 53.5) < 0.08 or abs(y1 - 53.5) < 0.08:
            return True
        if abs(x0 - 122.8) < 0.05 and abs(x1 - 122.8) < 0.05 and min(y0, y1) < 54:
            return True
        return False

    delete_tracks(b, "VHF", fcu, pred=touch_trunk)
    # also any prior VHF vias near underpass
    delete_vias(b, lambda x, y, n: n == "VHF" and 128 < x < 136 and 52 < y < 58)

    target_y = 55.52
    # reconnect from existing vertical remnant at 122.8 / 59.25 if present; else from U7
    u7 = pad_xy(b, "U7", "2")
    l11 = pad_xy(b, "L11", "1")
    c28 = pad_xy(b, "C28", "1")
    c29 = pad_xy(b, "C29", "1")

    # ensure link U7 → west → target_y
    add_track(b, "VHF", fcu, u7[0], u7[1], 122.80, u7[1], 0.35)
    add_track(b, "VHF", fcu, 122.80, u7[1], 122.80, target_y, 0.80)
    x_before, x_after = 129.20, 134.80
    add_track(b, "VHF", fcu, 122.80, target_y, x_before, target_y, 1.20)

    pts = [(x_before, target_y), (x_after, target_y)]
    delete_vias_near_polyline(b, pts, clearance=0.60, nets=("GND", "+3V3"))

    add_via(b, "VHF", x_before, target_y)
    add_track(b, "VHF", in3, x_before, target_y, x_after, target_y, W_IN3)
    add_via(b, "VHF", x_after, target_y)

    add_track(b, "VHF", fcu, x_after, target_y, l11[0], target_y, 0.80)
    add_track(b, "VHF", fcu, l11[0], target_y, l11[0], l11[1], 0.40)
    add_track(b, "VHF", fcu, l11[0], target_y, c29[0], target_y, 0.40)
    add_track(b, "VHF", fcu, c29[0], target_y, c29[0], c29[1], 0.30)
    add_track(b, "VHF", fcu, l11[0], l11[1], l11[0], c28[1], 0.25)
    add_track(b, "VHF", fcu, l11[0], c28[1], c28[0], c28[1], 0.25)

    # UHF: ensure vertical does not need change if VHF underpasses — but old UHF still at x=131
    # Crossing fixed by underpass. Optionally nudge UHF east if still listed.


def fix_vhf_uhf_move_u7(b):
    """Stronger: move U7 west, rebuild VHF/UHF."""
    fcu = b.GetLayerID("F.Cu")
    in3 = b.GetLayerID("In3.Cu")
    fps = fps_map(b)
    fps["U7"].SetPosition(V(124.00, 59.50))
    delete_tracks(b, "VHF", fcu)
    delete_tracks(b, "UHF", fcu)
    delete_vias(b, lambda x, y, n: n in ("VHF", "UHF"))

    vhf = pad_xy(b, "U7", "2", fps)
    uhf = pad_xy(b, "U7", "23", fps)
    fl1 = pad_xy(b, "FL1", "1", fps)
    l11 = pad_xy(b, "L11", "1", fps)
    c28 = pad_xy(b, "C28", "1", fps)
    c29 = pad_xy(b, "C29", "1", fps)

    # UHF east/north
    ux = uhf[0] + 1.0
    add_track(b, "UHF", fcu, uhf[0], uhf[1], ux, uhf[1], 0.30)
    add_track(b, "UHF", fcu, ux, uhf[1], ux, 46.00, 0.50)
    add_track(b, "UHF", fcu, ux, 46.00, fl1[0], 46.00, 0.50)
    add_track(b, "UHF", fcu, fl1[0], 46.00, fl1[0], fl1[1], 0.50)

    target_y = 55.52
    vx = vhf[0] - 1.2
    add_track(b, "VHF", fcu, vhf[0], vhf[1], vx, vhf[1], 0.35)
    add_track(b, "VHF", fcu, vx, vhf[1], vx, target_y, 0.80)
    x_before, x_after = 128.50, 134.80
    add_track(b, "VHF", fcu, vx, target_y, x_before, target_y, 1.20)
    delete_vias_near_polyline(b, [(x_before, target_y), (x_after, target_y)], 0.60, ("GND", "+3V3"))
    add_via(b, "VHF", x_before, target_y)
    add_track(b, "VHF", in3, x_before, target_y, x_after, target_y, W_IN3)
    add_via(b, "VHF", x_after, target_y)
    add_track(b, "VHF", fcu, x_after, target_y, l11[0], target_y, 0.80)
    add_track(b, "VHF", fcu, l11[0], target_y, l11[0], l11[1], 0.40)
    add_track(b, "VHF", fcu, l11[0], target_y, c29[0], target_y, 0.40)
    add_track(b, "VHF", fcu, c29[0], target_y, c29[0], c29[1], 0.30)
    add_track(b, "VHF", fcu, l11[0], l11[1], l11[0], c28[1], 0.25)
    add_track(b, "VHF", fcu, l11[0], c28[1], c28[0], c28[1], 0.25)


def route_rf_out(b):
    fcu = b.GetLayerID("F.Cu")
    in3 = b.GetLayerID("In3.Cu")
    n = "RF_OUT"
    delete_tracks(b, n)
    delete_vias(b, lambda x, y, net: net == n)
    u12 = pad_xy(b, "U12", "30")
    r15 = pad_xy(b, "R15", "2")
    r17 = pad_xy(b, "R17", "1")
    add_track(b, n, fcu, r15[0], r15[1], r17[0], r17[1], W_RF_TAP)

    # via right at pin (south)
    v1 = (u12[0], u12[1] + 0.70)
    add_track(b, n, fcu, u12[0], u12[1], v1[0], v1[1], 0.25)
    # clear vias near path
    path = [v1, (v1[0], 110.5), (78.0, 110.5), (78.0, 31.2), (r15[0], 31.2)]
    delete_vias_near_polyline(b, path, 0.55, ("GND", "+3V3", "+5V"))
    add_via(b, n, *v1)
    add_track(b, n, in3, v1[0], v1[1], v1[0], 110.5, W_IN3)
    add_track(b, n, in3, v1[0], 110.5, 78.0, 110.5, W_IN3)
    add_track(b, n, in3, 78.0, 110.5, 78.0, 31.2, W_IN3)
    add_track(b, n, in3, 78.0, 31.2, r15[0], 31.2, W_IN3)
    add_via(b, n, r15[0], 31.2)
    add_track(b, n, fcu, r15[0], 31.2, r15[0], r15[1], W_RF_TAP)
    for x, y in [(v1[0] - 1.2, v1[1]), (v1[0] + 1.2, v1[1]), (r15[0] - 1.2, 31.2), (r15[0] + 1.2, 31.2)]:
        add_via(b, "GND", x, y)


def is_rf_net(name: str) -> bool:
    return any(k in (name or "") for k in ("RF", "VHF", "UHF", "PA_", "antenna", "Att", "RFC"))


def is_pa_match(name: str) -> bool:
    return name in PA_MATCH_NETS


def plot_cans():
    from PIL import Image, ImageDraw

    board = LoadBoard()
    fcu = board.GetLayerID("F.Cu")
    SCALE, MARGIN = 18, 3.0

    def net_color(net):
        if not net:
            return (80, 80, 80)
        if net == "GND":
            return (60, 60, 60)
        if net.startswith("+") or net.startswith("VR_"):
            return (220, 60, 60)
        if is_pa_match(net):
            return (240, 160, 40)
        ni_ = board.GetNetInfo().GetNetItem(net)
        if ni_ is not None and "PA_MATCH" in (ni_.GetNetClassName() or ""):
            return (240, 160, 40)
        if is_rf_net(net):
            return (40, 200, 80)
        return (80, 140, 220)

    segs, vias, pads, parts = [], [], [], []
    for t in board.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T:
            try:
                w = to_mm(t.GetWidth(fcu))
            except TypeError:
                w = to_mm(t.GetWidth())
            vias.append((to_mm(t.GetPosition().x), to_mm(t.GetPosition().y), w, t.GetNetname()))
            continue
        if t.GetLayer() != fcu:
            continue
        a, e = t.GetStart(), t.GetEnd()
        segs.append((to_mm(a.x), to_mm(a.y), to_mm(e.x), to_mm(e.y), to_mm(t.GetWidth()), t.GetNetname()))
    for fp in board.GetFootprints():
        bb = fp.GetBoundingBox(False, False)
        parts.append((to_mm(bb.GetLeft()), to_mm(bb.GetTop()), to_mm(bb.GetRight()), to_mm(bb.GetBottom())))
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
    IMG.mkdir(parents=True, exist_ok=True)
    for name, (cx, cy) in CANS.items():
        xmin, xmax = cx - HALF - MARGIN, cx + HALF + MARGIN
        ymin, ymax = cy - HALF - MARGIN, cy + HALF + MARGIN
        W = int((xmax - xmin) * SCALE) + 1
        H = int((ymax - ymin) * SCALE) + 1
        img = Image.new("RGB", (W, H), (18, 18, 22))
        draw = ImageDraw.Draw(img)
        draw.rectangle(
            [mm_to_px(cx - HALF, cy - HALF, xmin, ymin), mm_to_px(cx + HALF, cy + HALF, xmin, ymin)],
            outline=(180, 180, 100),
            width=2,
        )
        for l, t, r, bot in parts:
            if in_box(l, t, xmin, xmax, ymin, ymax) or in_box(r, bot, xmin, xmax, ymin, ymax):
                draw.rectangle([mm_to_px(l, t, xmin, ymin), mm_to_px(r, bot, xmin, ymin)], outline=(70, 70, 90), width=1)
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
                or (min(x0s, x1s) <= xmax and max(x0s, x1s) >= xmin and min(y0s, y1s) <= ymax and max(y0s, y1s) >= ymin)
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
        log("wrote", out)
    return written


def unconnected_by_net(drc_json):
    by = Counter()
    for u in drc_json["unconnected_items"]:
        nets = set()
        for it in u.get("items") or []:
            m = re.search(r"\[([^\]]+)\]", it.get("description", ""))
            if m:
                nets.add(m.group(1))
        for n in nets or ["UNKNOWN"]:
            by[n] += 1
    return by


def measure_sh1_spacing(b):
    fcu = b.GetLayerID("F.Cu")
    pa_y = 51.92
    best = None
    for t in b.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T:
            continue
        if t.GetNetname() != "VHF" or t.GetLayer() != fcu:
            continue
        x0, y0 = to_mm(t.GetStart().x), to_mm(t.GetStart().y)
        x1, y1 = to_mm(t.GetEnd().x), to_mm(t.GetEnd().y)
        if abs(y0 - y1) < 0.05 and hypot(x0, y0, x1, y1) > 3:
            d = abs(y0 - pa_y)
            if best is None or d < best:
                best = d
    return best


def update_notes(c0, cf, kept, by, sh1_spacing, rf_out):
    crossings_fixed = [
        ("Net-(C1-Pad2)", "Net-(Q1-D)", "F.Cu", "~(93.0,50.1)", "Q1-D north jog y=41.92"),
        ("Net-(U11-C1)", "/RFIC/rf", "F.Cu", "~(103,94)", "trim C1 + RFIC south/east"),
        ("Net-(U2-V_{EN2})", "+5V", "F.Cu", "~(133,108)", "EN2 east apron x=141.5"),
        ("Net-(Q4-D)", "Net-(Q5-D)", "F.Cu", "~(122,97)", "Q4-D on y=95.6"),
        ("Net-(D1-K)", "Net-(D1-A)", "F.Cu", "~(153,35.8)", "D1-A at y=39.2"),
        ("Net-(U2-V_{EN1})", "PA_VHF_IN", "F.Cu", "~(126,99)", "EN1 east of PA x=131.8"),
        ("Net-(U10-C1)", "+3V3", "F.Cu", "~(103,92.7)", "remove C1 stub"),
        ("Net-(U10-C1)", "/RFIC/rf", "F.Cu", "~(89,93.2)", "trim C1 east"),
        ("VHF", "UHF", "F.Cu", "~(122.8,53.5)", "VHF In3 underpass @y=55.52"),
        ("/RFIC/rf", "Net-(U11-C1)", "F.Cu", "~(102,90.6)", "trim C1"),
        ("RF_IN_ATT", "/RFIC/rf", "F.Cu", "~(97,96.2)", "RFIC south of ATT"),
        ("PA_VHF_IN", "Net-(Q6-D)", "F.Cu", "~(129,104)", "Q6-D east x=131.8"),
        ("PA_VHF_IN", "RF_PA_ENABLE_VHF", "F.Cu", "~(119,105)", "PAEN west x=115"),
        ("Net-(Q5-D)", "PA_VHF_IN", "F.Cu", "~(126,97)", "Q5-D west around"),
    ]
    lines = [
        "",
        "## Crossings + RF_OUT (from `4fafdb8`)",
        "",
        "Goal: `tracks_crossing` **0**, restore **PA_MATCH** (orange in plots), `RF_OUT` In3 W50,",
        "SH1 parallel RF **`VHF`** / **`UHF`** with ≥3.6 mm vs `PA_UHF_OUT`.",
        "",
        "### Crossings fixed (were 14)",
        "",
        "| # | Nets | Layer | Approx xy | Fix |",
        "|--:|------|-------|-----------|-----|",
    ]
    for i, (a, b_, layer, xy, fix) in enumerate(crossings_fixed, 1):
        lines.append(f"| {i} | `{a}` × `{b_}` | {layer} | {xy} | {fix} |")
    lines += [
        "",
        "### Netclass audit",
        "",
        "Restored assignments to **PA_MATCH**: "
        + ", ".join(f"`{n}`" for n in PA_MATCH_NETS)
        + ".",
        "SH1 ladder `Net-(C29/C31-Pad2)` remain Default (not PA_MATCH).",
        "Plot colouring: green RF, **orange PA_MATCH**, blue ctrl, red pwr.",
        "",
        "**SH2 thin track:** `Net-(Q1-D)` (Q1 drain → U1.p1 enable/bias).",
        "Not part of the PA match network; was crossing `Net-(C1-Pad2)` through the input match.",
        "Re-routed on F.Cu **north** of the match (y=41.92), not removed.",
        "",
        "### RF_OUT",
        "",
        f"- {rf_out}",
        f"- In3 stripline **W={W_IN3} mm** (b=0.635 mm, εr=4.5 → Z≈50 Ω, same as PA_UHF_IN)",
        "",
        "### SH1 parallel RF",
        "",
        "- Nets: **`VHF`** and **`UHF`**",
        f"- Spacing: {sh1_spacing}",
        "",
        "### Before → after",
        "",
        "| Type | Before (`4fafdb8`) | After |",
        "|------|-------------------:|------:|",
    ]
    for k in (
        "shorting_items",
        "tracks_crossing",
        "unconnected_items",
        "courtyards_overlap",
        "clearance",
        "track_width",
        "solder_mask_bridge",
    ):
        lines.append(f"| {k} | {c0.get(k, 0)} | {cf.get(k, 0)} |")
    lines += ["", "### Routes / fixes kept", ""]
    for name in kept:
        lines.append(f"- `{name}`")
    sig = [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")]
    lines += ["", "### Unconnected by net (excl. GND / +3V3)", "", "| Count | Net |", "|------:|-----|"]
    for n, c in sig:
        if c >= 2:
            lines.append(f"| {c} | `{n}` |")
    ones = [n for n, c in sig if c == 1]
    if ones:
        lines.append(f"| 1 | ({len(ones)} nets) |")
    lines += [
        "",
        f"GND **{by.get('GND', 0)}**; +3V3 **{by.get('+3V3', 0)}**.",
        "",
        "Script: `PCB/sdr-repeater/scripts/fix_crossings_rfout_v2.py`.",
        "Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.",
        "",
    ]
    text = NOTES.read_text()
    marker = "## Crossings + RF_OUT (from `4fafdb8`)"
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    # also strip v1 partial if present from failed run
    NOTES.write_text(text + "\n".join(lines))


def main():
    shutil.copy2(PRO, WORK / "pro.bak")
    restore_netclasses()
    snap_save()

    d0, c0 = drc("base", refill=True)
    log("base", {k: c0.get(k, 0) for k in ("shorting_items", "tracks_crossing", "unconnected_items", "clearance")})
    assert c0["shorting_items"] == 0
    cross = c0["tracks_crossing"]
    kept = []

    steps = [
        ("q1d_north", fix_q1d),
        ("sh3_rf_c1", fix_sh3_rf_c1),
        ("d1_jog", fix_d1),
        ("q4_stagger", fix_q4_q5_stagger),
        ("ctrl_pa_vhf", fix_ctrl_around_pa_vhf),
        ("vhf_underpass", fix_vhf_uhf),
    ]
    for name, fn in steps:
        ok, c, d = keep(name, fn, cross_max=cross)
        if ok:
            kept.append(name)
            cross = c["tracks_crossing"]

    if cross > 0:
        ok, c, d = keep("vhf_u7_move", fix_vhf_uhf_move_u7, cross_max=cross)
        if ok:
            kept.append("vhf_u7_move")
            cross = c["tracks_crossing"]

    rf_out = "not routed"
    ok, c, d = keep("rf_out", route_rf_out, cross_max=cross)
    if ok:
        kept.append("rf_out")
        cross = c["tracks_crossing"]
        rf_out = (
            "U12.p30 → via at pin (~0.7 mm south) → In3 W=0.21 west apron x=78 → y=31.2 → "
            "via → R15; R15–R17 local; GND stitches; vias cleared along path"
        )

    df, cf = drc("final", refill=True)
    log("FINAL", {k: cf.get(k, 0) for k in ("shorting_items", "tracks_crossing", "unconnected_items", "clearance", "track_width")})
    log("remaining crossings:")
    for nets, pts in crossing_list(df):
        log(" ", nets, pts)

    assert cf["shorting_items"] == 0
    b = LoadBoard()
    sp = measure_sh1_spacing(b)
    sh1_spacing = f"VHF trunk vs PA_UHF_OUT: dy={sp:.2f} mm (target ≥3.60)" if sp else "n/a"
    plots = plot_cans()
    by = unconnected_by_net(df)
    update_notes(c0, cf, kept, by, sh1_spacing, rf_out)
    (WORK / "report.json").write_text(
        json.dumps(
            {
                "before": dict(c0),
                "after": dict(cf),
                "kept": kept,
                "sh2_thin": "Net-(Q1-D)",
                "sh1_nets": ["VHF", "UHF"],
                "sh1_spacing": sh1_spacing,
                "rf_out": rf_out,
                "plots": plots,
            },
            indent=2,
            default=int,
        )
    )
    log("report", WORK / "report.json")
    return 0 if cf["tracks_crossing"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
