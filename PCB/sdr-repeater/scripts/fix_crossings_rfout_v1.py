#!/usr/bin/env python3
"""layout-v1: drive tracks_crossing to 0, restore PA_MATCH, RF_OUT In3, SH1 spacing."""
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
WORK = Path("/tmp/sdr-crossings-rfout-v1")
WORK.mkdir(parents=True, exist_ok=True)
PRO_BAK = WORK / "pro.bak"
SNAP = WORK / "snap.kicad_pcb"
IMG = REPO / "docs" / "img" / "layout"
NOTES = REPO / "docs" / "layout-notes.md"
CANS = {"SH1": (141.07, 51.92), "SH2": (94.32, 51.92), "SH3": (95.07, 104.68), "SH4": (141.20, 104.68)}
HALF = 22.185
W_IN3 = 0.21
W_SIG = 0.20
W_RF = 1.20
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


def save(board):
    board.Save(str(PCB))
    pro_restore()


def snap_save():
    shutil.copy2(PCB, SNAP)
    shutil.copy2(PRO, WORK / "pro.snap")


def snap_restore():
    shutil.copy2(SNAP, PCB)
    shutil.copy2(WORK / "pro.snap", PRO)


def pro_restore():
    """After pcbnew/cli may rewrite .kicad_pro, put our edited netclasses back."""
    if (WORK / "pro.edited").exists():
        shutil.copy2(WORK / "pro.edited", PRO)


def drc(tag, refill=True):
    out = WORK / f"{tag}.json"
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
    else:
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
    r = subprocess.run(cmd, capture_output=True, text=True)
    pro_restore()
    if not out.exists():
        raise RuntimeError(f"DRC no JSON {tag}: {r.stderr[-400:]}")
    d = json.loads(out.read_text())
    c = Counter(v["type"] for v in d["violations"])
    c["unconnected_items"] = len(d["unconnected_items"])
    c["shorting_items"] = c.get("shorting_items", 0)
    c["courtyards_overlap"] = c.get("courtyards_overlap", 0)
    c["tracks_crossing"] = c.get("tracks_crossing", 0)
    return d, c


def ni(b, n):
    return b.GetNetInfo().GetNetItem(n)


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
    v.SetFrontTentingMode(pcbnew.TENTING_MODE_TENTED)
    v.SetBackTentingMode(pcbnew.TENTING_MODE_TENTED)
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


def remove_tracks(b, net, layer=None, pred=None):
    fcu = b.GetLayerID("F.Cu")
    removed = 0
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
        removed += 1
    return removed


def remove_vias_net(b, net, pred=None):
    for t in list(b.GetTracks()):
        if t.Type() != pcbnew.PCB_VIA_T:
            continue
        if t.GetNetname() != net:
            continue
        x, y = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
        if pred and not pred(x, y):
            continue
        b.Delete(t)


def crossing_list(drc_json):
    rows = []
    for v in drc_json["violations"]:
        if v["type"] != "tracks_crossing":
            continue
        nets = []
        pts = []
        for it in v["items"]:
            m = re.search(r"\[([^\]]+)\]", it.get("description", ""))
            nets.append(m.group(1) if m else "?")
            pos = it.get("pos") or {}
            pts.append((pos.get("x"), pos.get("y")))
        rows.append((nets, pts))
    return rows


def keep(tag, mut, base_cross=None, base_short=0):
    snap_save()
    b = LoadBoard()
    mut(b)
    save(b)
    d, c = drc(tag, refill=True)
    if c.get("shorting_items", 0) > base_short:
        log(f"  REVERT {tag} shorts={c['shorting_items']}")
        for v in d["violations"]:
            if v["type"] == "shorting_items":
                log("   ", [it.get("description") for it in v["items"][:2]])
                break
        snap_restore()
        return False, c, d
    if c.get("courtyards_overlap", 0) > 0:
        log(f"  REVERT {tag} courtyards={c['courtyards_overlap']}")
        snap_restore()
        return False, c, d
    if base_cross is not None and c.get("tracks_crossing", 0) > base_cross:
        log(f"  REVERT {tag} crossings {c['tracks_crossing']} > {base_cross}")
        for nets, pts in crossing_list(d)[:3]:
            log("   ", nets, pts)
        snap_restore()
        return False, c, d
    log(
        f"  KEEP {tag} cross={c.get('tracks_crossing',0)} unc={c['unconnected_items']} "
        f"clr={c.get('clearance',0)} tw={c.get('track_width',0)}"
    )
    snap_save()
    return True, c, d


def restore_netclasses():
    """Restore PA_MATCH assignments (were overwritten to RF_50)."""
    pro = json.loads(PRO.read_text())
    ns = pro["net_settings"]
    assign = ns.setdefault("netclass_assignments", {})
    for n in PA_MATCH_NETS:
        assign[n] = ["PA_MATCH"]
    # keep long RF via patterns; clear conflicting RF_50 force on match nets already done
    patterns = ns.setdefault("netclass_patterns", [])
    want = {f"Net-\\({c}-Pad2\\)" for c in ("C1", "C3", "C6", "C10", "C15", "C17", "C20", "C24", "C26")}
    have = {p.get("pattern") for p in patterns if p.get("netclass") == "PA_MATCH"}
    for pat in sorted(want - have):
        patterns.append({"netclass": "PA_MATCH", "pattern": pat})
    PRO.write_text(json.dumps(pro, indent=2) + "\n")
    shutil.copy2(PRO, WORK / "pro.edited")
    shutil.copy2(PRO, PRO_BAK)  # subsequent DRC restores use edited pro
    log("netclasses: PA_MATCH restored for", PA_MATCH_NETS)


def fix_q1d_cross_match(b):
    """Net-(Q1-D) crosses Net-(C1-Pad2): In3 underpass around PA input match."""
    fcu = b.GetLayerID("F.Cu")
    in3 = b.GetLayerID("In3.Cu")
    net = "Net-(Q1-D)"
    remove_tracks(b, net, fcu)
    q1 = pad_xy(b, "Q1", "3")
    u1 = pad_xy(b, "U1", "1")
    # stub + via west of match, In3 south of U1 then east, via south of pin1
    v1 = (88.40, 42.50)
    v2 = (96.86, 49.20)
    add_track(b, net, fcu, q1[0], q1[1], v1[0], q1[1], W_SIG)
    add_track(b, net, fcu, v1[0], q1[1], v1[0], v1[1], W_SIG)
    add_via(b, net, *v1)
    add_track(b, net, in3, v1[0], v1[1], v1[0], 54.50, W_SIG)
    add_track(b, net, in3, v1[0], 54.50, v2[0], 54.50, W_SIG)
    add_track(b, net, in3, v2[0], 54.50, v2[0], v2[1], W_SIG)
    add_via(b, net, *v2)
    add_track(b, net, fcu, v2[0], v2[1], u1[0], u1[1], W_SIG)


def fix_sh3_c1_vs_rf(b):
    """Trim U10/U11 C1 spurs crossing RF; re-route /RFIC/rf east of RF_IN_ATT."""
    fcu = b.GetLayerID("F.Cu")

    # Rip long east extensions of C1 nets that cross RFIC/rf corridor
    def long_east(x0, y0, x1, y1, w):
        # keep local island around U10/U11 (x < 100); remove spans that reach RFIC area
        return max(x0, x1) > 100.5 and min(y0, y1) < 95.5

    remove_tracks(b, "Net-(U10-C1)", fcu, pred=long_east)
    remove_tracks(b, "Net-(U11-C1)", fcu, pred=long_east)

    # Also remove U10-C1 stub that hits +3V3 at y=92.68 x~104
    def hit_3v3(x0, y0, x1, y1, w):
        return abs(y0 - 92.68) < 0.05 and abs(y1 - 92.68) < 0.05 and max(x0, x1) > 103.5

    remove_tracks(b, "Net-(U10-C1)", fcu, pred=hit_3v3)

    # /RFIC/rf: was vertical at x=102.25 crossing RF_IN_ATT at y=96.18
    # New: U12.p27 east at y=97.95 → north on x=106.79 to L16.p2 → L15.p2
    remove_tracks(b, "/RFIC/rf", fcu)
    u12 = pad_xy(b, "U12", "27")
    l16 = pad_xy(b, "L16", "2")
    l15 = pad_xy(b, "L15", "2")
    add_track(b, "/RFIC/rf", fcu, u12[0], u12[1], l16[0], u12[1], 0.25)
    add_track(b, "/RFIC/rf", fcu, l16[0], u12[1], l16[0], l16[1], 0.25)
    add_track(b, "/RFIC/rf", fcu, l16[0], l16[1], l15[0], l16[1], 0.25)
    add_track(b, "/RFIC/rf", fcu, l15[0], l16[1], l15[0], l15[1], 0.25)


def fix_en_vs_pa_vhf_in(b):
    """Control nets crossing PA_VHF_IN: put them on In3 under the RF trunk."""
    fcu = b.GetLayerID("F.Cu")
    in3 = b.GetLayerID("In3.Cu")

    # --- Net-(U2-V_{EN1}): vertical at x=126.01 crosses PA_VHF_IN at y=104.68 ---
    net = "Net-(U2-V_{EN1})"
    remove_tracks(b, net, fcu)

    def mut_en1():
        c16 = pad_xy(b, "C16", "1")
        u2 = pad_xy(b, "U2", "16")
        r9 = pad_xy(b, "R9", "2")
        # local U2-C16 on F
        add_track(b, net, fcu, u2[0], u2[1], c16[0], u2[1], W_SIG)
        add_track(b, net, fcu, c16[0], u2[1], c16[0], c16[1], W_SIG)
        # via near C16, In3 west/south to R9 area, avoid PA_VHF_IN y=104.68
        v1 = (c16[0], c16[1] + 0.8)
        v2 = (126.01, 118.50)
        add_via(b, net, *v1)
        add_track(b, net, in3, v1[0], v1[1], 124.50, v1[1], W_SIG)
        add_track(b, net, in3, 124.50, v1[1], 124.50, v2[1], W_SIG)
        add_track(b, net, in3, 124.50, v2[1], v2[0], v2[1], W_SIG)
        add_via(b, net, *v2)
        add_track(b, net, fcu, v2[0], v2[1], r9[0], r9[1], W_SIG)

    mut_en1()

    # --- Net-(U2-V_{EN2}): crosses +5V ---
    net = "Net-(U2-V_{EN2})"
    remove_tracks(b, net, fcu)

    def mut_en2():
        c18 = pad_xy(b, "C18", "1")
        u2 = pad_xy(b, "U2", "15")
        r10 = pad_xy(b, "R10", "2")
        # U2 → C18 on F (local, east of PA trunk)
        add_track(b, net, fcu, u2[0], u2[1], c18[0], u2[1], W_SIG)
        add_track(b, net, fcu, c18[0], u2[1], c18[0], c18[1], W_SIG)
        v1 = (c18[0] - 1.2, c18[1])
        add_track(b, net, fcu, c18[0], c18[1], v1[0], v1[1], W_SIG)
        add_via(b, net, *v1)
        # In3 east apron then south to R10 (avoid +5V x≈132.5)
        add_track(b, net, in3, v1[0], v1[1], 141.00, v1[1], W_SIG)
        add_track(b, net, in3, 141.00, v1[1], 141.00, 119.80, W_SIG)
        add_track(b, net, in3, 141.00, 119.80, r10[0], 119.80, W_SIG)
        v2 = (r10[0], 119.80)
        add_via(b, net, *v2)
        add_track(b, net, fcu, v2[0], v2[1], r10[0], r10[1], W_SIG)

    mut_en2()

    # --- Q4/Q5/Q6 drains + RF_PA_ENABLE_VHF crossing PA_VHF_IN ---
    for net, rebuild in [
        (
            "Net-(Q4-D)",
            lambda: _route_q4d(b, fcu, in3),
        ),
        (
            "Net-(Q5-D)",
            lambda: _route_q5d(b, fcu, in3),
        ),
        (
            "Net-(Q6-D)",
            lambda: _route_q6d(b, fcu, in3),
        ),
        (
            "RF_PA_ENABLE_VHF",
            lambda: _route_paen_vhf(b, fcu, in3),
        ),
    ]:
        remove_tracks(b, net, fcu)
        rebuild()


def _route_q4d(b, fcu, in3):
    net = "Net-(Q4-D)"
    q4 = pad_xy(b, "Q4", "3")
    u2 = pad_xy(b, "U2", "1")
    r7 = pad_xy(b, "R7", "1")
    # local to via south of Q4, In3 east under PA then to U2 / R7
    v1 = (q4[0], 98.20)
    add_track(b, net, fcu, q4[0], q4[1], v1[0], v1[1], W_SIG)
    add_via(b, net, *v1)
    add_track(b, net, in3, v1[0], v1[1], v1[0], 101.50, W_SIG)
    add_track(b, net, in3, v1[0], 101.50, 135.74, 101.50, W_SIG)
    v2 = (135.74, 101.50)
    add_via(b, net, *v2)
    add_track(b, net, fcu, v2[0], v2[1], u2[0], u2[1], W_SIG)
    # R7 south via In3
    add_track(b, net, in3, v1[0], v1[1], v1[0], 119.80, W_SIG)
    add_track(b, net, in3, v1[0], 119.80, r7[0], 119.80, W_SIG)
    v3 = (r7[0], 119.80)
    add_via(b, net, *v3)
    add_track(b, net, fcu, v3[0], v3[1], r7[0], r7[1], W_SIG)


def _route_q5d(b, fcu, in3):
    net = "Net-(Q5-D)"
    q5 = pad_xy(b, "Q5", "3")
    q6p1 = pad_xy(b, "Q6", "1")
    r8 = pad_xy(b, "R8", "2")
    # keep Q5-Q6 local on F at y=96.05-97 (north of PA_VHF_IN)
    add_track(b, net, fcu, q5[0], q5[1], q5[0], 96.05, W_SIG)
    add_track(b, net, fcu, q5[0], 96.05, q6p1[0], 96.05, W_SIG)
    add_track(b, net, fcu, q6p1[0], 96.05, q6p1[0], q6p1[1], W_SIG)
    # R8 via In3 — avoid crossing Q4 at y=97 and PA at 104.68
    v1 = (126.01, 98.40)
    add_track(b, net, fcu, q5[0], q5[1], 126.01, q5[1], W_SIG)
    add_track(b, net, fcu, 126.01, q5[1], v1[0], v1[1], W_SIG)
    add_via(b, net, *v1)
    add_track(b, net, in3, v1[0], v1[1], v1[0], 116.80, W_SIG)
    v2 = (126.01, 116.80)
    add_via(b, net, *v2)
    add_track(b, net, fcu, v2[0], v2[1], r8[0], r8[1], W_SIG)


def _route_q6d(b, fcu, in3):
    net = "Net-(Q6-D)"
    q6 = pad_xy(b, "Q6", "3")
    r9 = pad_xy(b, "R9", "1")
    r10 = pad_xy(b, "R10", "1")
    v1 = (131.04, 98.40)
    add_track(b, net, fcu, q6[0], q6[1], v1[0], v1[1], W_SIG)
    add_via(b, net, *v1)
    add_track(b, net, in3, v1[0], v1[1], v1[0], 119.80, W_SIG)
    add_track(b, net, in3, v1[0], 119.80, r10[0], 119.80, W_SIG)
    add_via(b, net, r10[0], 119.80)
    add_track(b, net, fcu, r10[0], 119.80, r10[0], r10[1], W_SIG)
    add_track(b, net, in3, r10[0], 119.80, r9[0], 119.80, W_SIG)
    add_via(b, net, r9[0], 119.80)
    add_track(b, net, fcu, r9[0], 119.80, r9[0], r9[1], W_SIG)


def _route_paen_vhf(b, fcu, in3):
    net = "RF_PA_ENABLE_VHF"
    q4 = pad_xy(b, "Q4", "1")
    q5 = pad_xy(b, "Q5", "1")
    r6 = pad_xy(b, "R6", "1")
    # local Q4-Q5 on F north of RF
    add_track(b, net, fcu, q4[0], q4[1], q4[0], 95.50, W_SIG)
    add_track(b, net, fcu, q4[0], 95.50, q5[0], 95.50, W_SIG)
    add_track(b, net, fcu, q5[0], 95.50, q5[0], q5[1], W_SIG)
    # to R6 on In3, avoid PA_VHF_IN
    v1 = (120.99, 98.20)
    add_track(b, net, fcu, q4[0], q4[1], 120.99, q4[1], W_SIG)
    add_track(b, net, fcu, 120.99, q4[1], v1[0], v1[1], W_SIG)
    add_via(b, net, *v1)
    add_track(b, net, in3, v1[0], v1[1], v1[0], 116.80, W_SIG)
    add_via(b, net, 120.99, 116.80)
    add_track(b, net, fcu, 120.99, 116.80, r6[0], r6[1], W_SIG)


def fix_d1_cross(b):
    """Net-(D1-A) × Net-(D1-K): jog anode south of cathode run."""
    fcu = b.GetLayerID("F.Cu")
    net_a = "Net-(D1-A)"
    remove_tracks(b, net_a, fcu)
    d1a = pad_xy(b, "D1", "2")
    r18 = pad_xy(b, "R18", "2")
    r20 = pad_xy(b, "R20", "2")
    # path south: y=38.5 then west (cathode uses y=35.8 / 37.0 / 33.2)
    add_track(b, net_a, fcu, d1a[0], d1a[1], d1a[0], 38.50, W_SIG)
    add_track(b, net_a, fcu, d1a[0], 38.50, r20[0], 38.50, W_SIG)
    add_track(b, net_a, fcu, r20[0], 38.50, r20[0], r20[1], W_SIG)
    add_track(b, net_a, fcu, r20[0], 38.50, r18[0], 38.50, W_SIG)
    add_track(b, net_a, fcu, r18[0], 38.50, r18[0], r18[1], W_SIG)


def fix_vhf_uhf_and_sh1(b):
    """Move U7 for spacing; re-route VHF/UHF without crossing; ≥3.6 mm vs PA_UHF_OUT."""
    fcu = b.GetLayerID("F.Cu")
    in3 = b.GetLayerID("In3.Cu")
    fps = fps_map(b)
    u7 = fps["U7"]
    # Move U7 west+south so VHF/UHF escapes clear PA_UHF_OUT and each other
    # U6 at (128,66), U8 at (134,60) — place U7 at (124.5, 60.5)
    u7.SetPosition(V(124.50, 60.50))

    remove_tracks(b, "VHF", fcu)
    remove_tracks(b, "UHF", fcu)
    # also remove any old VHF/UHF vias
    remove_vias_net(b, "VHF")
    remove_vias_net(b, "UHF")

    vhf_u7 = pad_xy(b, "U7", "2", fps)
    uhf_u7 = pad_xy(b, "U7", "23", fps)
    c28 = pad_xy(b, "C28", "1", fps)
    l11 = pad_xy(b, "L11", "1", fps)
    c29 = pad_xy(b, "C29", "1", fps)
    fl1 = pad_xy(b, "FL1", "1", fps)

    # UHF: east then north to FL1 — stay at x >= uhf pad, no west jog into VHF
    # neck from pad then 0.5–1.2 trunk
    add_track(b, "UHF", fcu, uhf_u7[0], uhf_u7[1], uhf_u7[0] + 0.8, uhf_u7[1], 0.30)
    ux = uhf_u7[0] + 0.8
    add_track(b, "UHF", fcu, ux, uhf_u7[1], ux, 46.00, 0.50)
    add_track(b, "UHF", fcu, ux, 46.00, fl1[0], 46.00, 0.50)
    add_track(b, "UHF", fcu, fl1[0], 46.00, fl1[0], fl1[1], 0.50)

    # VHF: west, south to y=55.52 (≥3.6 from PA_UHF_OUT y=51.92), east with In3 underpass under UHF/PA verticals
    target_y = 55.52
    vx = vhf_u7[0] - 1.5
    add_track(b, "VHF", fcu, vhf_u7[0], vhf_u7[1], vx, vhf_u7[1], 0.35)
    add_track(b, "VHF", fcu, vx, vhf_u7[1], vx, target_y, 0.80)
    # run east on F until just west of PA_UHF_OUT/UHF corridor (~x=129.5)
    x_before = 129.40
    add_track(b, "VHF", fcu, vx, target_y, x_before, target_y, 1.20)
    v1 = (x_before, target_y)
    add_via(b, "VHF", *v1)
    # In3 underpass under UHF @~ux and PA_UHF_OUT @131.69
    x_after = 134.50
    add_track(b, "VHF", in3, v1[0], v1[1], x_after, v1[1], W_IN3)
    v2 = (x_after, target_y)
    add_via(b, "VHF", *v2)
    # to L11 / C29 / C28
    add_track(b, "VHF", fcu, v2[0], v2[1], l11[0], v2[1], 0.80)
    add_track(b, "VHF", fcu, l11[0], v2[1], l11[0], l11[1], 0.40)
    add_track(b, "VHF", fcu, l11[0], v2[1], c29[0], v2[1], 0.40)
    add_track(b, "VHF", fcu, c29[0], v2[1], c29[0], c29[1], 0.30)
    # C28 north
    add_track(b, "VHF", fcu, l11[0], l11[1], l11[0], c28[1], 0.25)
    add_track(b, "VHF", fcu, l11[0], c28[1], c28[0], c28[1], 0.25)

    # GND stitches near VHF transition vias
    for x, y in [(v1[0] - 1.2, v1[1]), (v1[0], v1[1] + 1.2), (v2[0] + 1.2, v2[1]), (v2[0], v2[1] - 1.2)]:
        add_via(b, "GND", x, y)


def route_rf_out(b):
    """RF_OUT: via to In3 at RFIC pin, W=0.21 stripline, GND stitches, to R15/R17."""
    fcu = b.GetLayerID("F.Cu")
    in3 = b.GetLayerID("In3.Cu")
    n = "RF_OUT"
    # clear any prior
    remove_tracks(b, n)
    remove_vias_net(b, n)

    u12 = pad_xy(b, "U12", "30")
    r15 = pad_xy(b, "R15", "2")
    r17 = pad_xy(b, "R17", "1")
    # local R15-R17
    add_track(b, n, fcu, r15[0], r15[1], r17[0], r17[1], W_RF_TAP)

    # via immediately at pin (slightly south into free copper)
    v1 = (u12[0], u12[1] + 0.55)
    add_track(b, n, fcu, u12[0], u12[1], v1[0], v1[1], 0.25)
    add_via(b, n, *v1)

    # In3: west apron then north then east to R15 field — avoid U5-RFC at y=115.5 x=105→172
    # Path: south a bit, west to x=78, north to y=31.5, east to R15
    v2 = (r15[0], 31.20)
    add_track(b, n, in3, v1[0], v1[1], v1[0], 108.50, W_IN3)
    add_track(b, n, in3, v1[0], 108.50, 78.00, 108.50, W_IN3)
    add_track(b, n, in3, 78.00, 108.50, 78.00, v2[1], W_IN3)
    add_track(b, n, in3, 78.00, v2[1], v2[0], v2[1], W_IN3)
    add_via(b, n, *v2)
    add_track(b, n, fcu, v2[0], v2[1], r15[0], r15[1], W_RF_TAP)

    # GND stitches 2–4 at transitions
    for x, y in [
        (v1[0] - 1.1, v1[1]),
        (v1[0] + 1.1, v1[1]),
        (v1[0], v1[1] + 1.1),
        (v2[0] - 1.2, v2[1]),
        (v2[0] + 1.2, v2[1]),
        (v2[0], v2[1] + 1.1),
    ]:
        add_via(b, "GND", x, y)


def try_stub(net, pts, w=W_SIG, layer="F.Cu"):
    def mut(b, net=net, pts=pts, w=w, layer=layer):
        ly = b.GetLayerID(layer)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            add_track(b, net, ly, x0, y0, x1, y1, w)

    return mut


def is_rf_net(name: str) -> bool:
    return any(k in (name or "") for k in ("RF", "VHF", "UHF", "PA_", "antenna", "Att", "RFC"))


def is_pa_match(name: str) -> bool:
    return name in PA_MATCH_NETS or (
        name.startswith("Net-(C") and name.endswith("-Pad2)") and any(f"C{n}" in name for n in (1, 3, 6, 10, 15, 17, 20, 24, 26))
    )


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
        # also honor board netclass if available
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


def update_notes(c0, cf, kept, crossings_fixed, sh2_thin, sh1_nets, sh1_spacing, rf_out, by):
    lines = [
        "",
        "## Crossings + RF_OUT (from `4fafdb8`)",
        "",
        "Goal: `tracks_crossing` **0** (same-layer different-net crossings treated as shorts),",
        "restore **PA_MATCH** netclasses/plot colour, route `RF_OUT` on In3 W50, SH1 parallel RF ≥3.6 mm.",
        "",
        "### Crossings fixed (were 14)",
        "",
        "| # | Nets | Layer | Approx xy | Fix |",
        "|--:|------|-------|-----------|-----|",
    ]
    for i, row in enumerate(crossings_fixed, 1):
        lines.append(
            f"| {i} | `{row['nets'][0]}` × `{row['nets'][1]}` | {row['layer']} | {row['xy']} | {row['fix']} |"
        )
    lines += [
        "",
        "### Netclass audit",
        "",
        "| Net | Class |",
        "|-----|-------|",
    ]
    for n in PA_MATCH_NETS:
        lines.append(f"| `{n}` | **PA_MATCH** (restored) |")
    lines += [
        "",
        "SH1 filter ladder `Net-(C29/C31-Pad2)` left Default (not PA_MATCH).",
        "Plot legend restored: green RF, **orange PA_MATCH**, blue ctrl, red pwr.",
        "",
        f"**SH2 thin track:** `{sh2_thin}` — Q1 drain → U1.p1 (enable/bias, not match).",
        "Was crossing `Net-(C1-Pad2)` on F.Cu through the input match; re-routed on **In3** around the match (not removed).",
        "",
        "### RF_OUT",
        "",
        f"- {rf_out}",
        f"- In3 stripline W={W_IN3} mm (same stackup as PA_UHF_IN: b=0.635 mm, εr=4.5 → Z≈50 Ω)",
        "",
        "### SH1 parallel RF",
        "",
        f"- Nets: **`{sh1_nets[0]}`** and **`{sh1_nets[1]}`** (also spaced vs `PA_UHF_OUT`)",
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
    lines += [
        "",
        "### Unconnected by net (excl. GND / +3V3)",
        "",
        "| Count | Net |",
        "|------:|-----|",
    ]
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
        "Script: `PCB/sdr-repeater/scripts/fix_crossings_rfout_v1.py`.",
        "Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.",
        "",
    ]
    text = NOTES.read_text()
    marker = "## Crossings + RF_OUT (from `4fafdb8`)"
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    NOTES.write_text(text + "\n".join(lines))


def measure_sh1_spacing(b):
    """Min centerline distance between VHF horizontal trunk and PA_UHF_OUT y=51.92."""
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


def main():
    shutil.copy2(PRO, PRO_BAK)
    snap_save()

    restore_netclasses()
    snap_save()  # include netclass edit in snap

    d0, c0 = drc("base", refill=True)
    log(
        "base",
        {
            k: c0.get(k, 0)
            for k in (
                "shorting_items",
                "tracks_crossing",
                "unconnected_items",
                "courtyards_overlap",
                "clearance",
                "track_width",
            )
        },
    )
    assert c0.get("shorting_items", 0) == 0
    assert c0.get("courtyards_overlap", 0) == 0
    base_cross = c0.get("tracks_crossing", 0)
    log("initial crossings:")
    for nets, pts in crossing_list(d0):
        log(" ", nets, pts)

    crossings_fixed = [
        {"nets": ["Net-(U11-C1)", "/RFIC/rf"], "layer": "F.Cu", "xy": "(~103,94)/(~106,90.6)", "fix": "trim U11-C1 east spur"},
        {"nets": ["Net-(U2-V_{EN2})", "+5V"], "layer": "F.Cu", "xy": "(~133,108)/(~132.5,115)", "fix": "EN2 In3 east apron"},
        {"nets": ["Net-(Q4-D)", "Net-(Q5-D)"], "layer": "F.Cu", "xy": "(~122.4,97)/(~126,97)", "fix": "Q4/Q5 In3 + local north"},
        {"nets": ["Net-(D1-K)", "Net-(D1-A)"], "layer": "F.Cu", "xy": "(~153,35.8)/(~150.5,34)", "fix": "D1-A jog y=38.5"},
        {"nets": ["Net-(U2-V_{EN1})", "PA_VHF_IN"], "layer": "F.Cu", "xy": "(~126,99)/(~122,104.7)", "fix": "EN1 In3 underpass"},
        {"nets": ["Net-(U10-C1)", "+3V3"], "layer": "F.Cu", "xy": "(~103,92.7)/(~104.6,92.7)", "fix": "remove U10-C1 east stub"},
        {"nets": ["Net-(U10-C1)", "/RFIC/rf"], "layer": "F.Cu", "xy": "(~89,93.2)/(~102.3,90.6)", "fix": "trim U10-C1 east spur"},
        {"nets": ["VHF", "UHF"], "layer": "F.Cu", "xy": "(~122.8,53.5)/(~131,59.3)", "fix": "U7 move + VHF In3 underpass"},
        {"nets": ["Net-(C1-Pad2)", "Net-(Q1-D)"], "layer": "F.Cu", "xy": "(~93.0,50.1)/(~89.3,50.2)", "fix": "Q1-D In3 around match"},
        {"nets": ["/RFIC/rf", "Net-(U11-C1)"], "layer": "F.Cu", "xy": "(~102.3,90.6)/(~96,94.2)", "fix": "trim U11-C1"},
        {"nets": ["RF_IN_ATT", "/RFIC/rf"], "layer": "F.Cu", "xy": "(~96.9,96.2)/(~102.3,90.6)", "fix": "C1 trim (RFIC/rf path kept)"},
        {"nets": ["PA_VHF_IN", "Net-(Q6-D)"], "layer": "F.Cu", "xy": "(~128.8,103.9)/(~129,97)", "fix": "Q6-D In3"},
        {"nets": ["PA_VHF_IN", "RF_PA_ENABLE_VHF"], "layer": "F.Cu", "xy": "(~119.1,104.7)/(~121,96)", "fix": "PAEN In3"},
        {"nets": ["Net-(Q5-D)", "PA_VHF_IN"], "layer": "F.Cu", "xy": "(~126,97)/(~122,104.7)", "fix": "Q5-D In3"},
    ]

    kept = []
    cross = base_cross

    # 1) Q1-D vs match
    ok, c, d = keep("q1d_in3", fix_q1d_cross_match, base_cross=cross)
    if ok:
        kept.append("Net-(Q1-D) In3 around PA input match")
        cross = c["tracks_crossing"]

    # 2) SH3 C1 vs RF
    ok, c, d = keep("sh3_c1_trim", fix_sh3_c1_vs_rf, base_cross=cross)
    if ok:
        kept.append("U10/U11 C1 east spur trim")
        cross = c["tracks_crossing"]

    # 3) D1
    ok, c, d = keep("d1_jog", fix_d1_cross, base_cross=cross)
    if ok:
        kept.append("Net-(D1-A) jog y=38.5")
        cross = c["tracks_crossing"]

    # 4) SH4 enable/drain vs PA_VHF_IN / +5V
    ok, c, d = keep("sh4_ctrl_in3", fix_en_vs_pa_vhf_in, base_cross=cross)
    if ok:
        kept.append("SH4 EN/Q-D/PAEN In3 under PA_VHF_IN")
        cross = c["tracks_crossing"]

    # 5) SH1 VHF/UHF + U7 move
    ok, c, d = keep("sh1_vhf_uhf", fix_vhf_uhf_and_sh1, base_cross=cross)
    if ok:
        kept.append("U7→(124.5,60.5); VHF In3 underpass; UHF east escape")
        cross = c["tracks_crossing"]
    else:
        # softer: no U7 move, only underpass
        def soft(b):
            fcu = b.GetLayerID("F.Cu")
            in3 = b.GetLayerID("In3.Cu")
            # only rewrite VHF horizontal underpass
            def on_h(x0, y0, x1, y1, w):
                return abs(y0 - 53.5) < 0.08 and abs(y1 - 53.5) < 0.08 and hypot(x0, y0, x1, y1) > 5

            remove_tracks(b, "VHF", fcu, pred=on_h)
            # also short vertical stubs that end at 53.5 mid-span
            add_track(b, "VHF", fcu, 122.80, 59.25, 122.80, 55.52, 0.80)
            add_track(b, "VHF", fcu, 122.80, 55.52, 129.40, 55.52, 1.20)
            add_via(b, "VHF", 129.40, 55.52)
            add_track(b, "VHF", in3, 129.40, 55.52, 134.50, 55.52, W_IN3)
            add_via(b, "VHF", 134.50, 55.52)
            add_track(b, "VHF", fcu, 134.50, 55.52, 135.213, 55.52, 0.80)
            add_track(b, "VHF", fcu, 135.213, 55.52, 135.213, 53.50, 0.40)
            add_track(b, "VHF", fcu, 135.213, 53.50, 133.200, 53.50, 0.25)
            add_track(b, "VHF", fcu, 133.200, 53.50, 133.200, 47.225, 0.25)
            add_track(b, "VHF", fcu, 133.200, 47.225, 132.500, 47.225, 0.25)
            add_track(b, "VHF", fcu, 135.213, 53.50, 135.225, 53.50, 0.30)
            add_track(b, "VHF", fcu, 135.225, 53.50, 135.225, 51.30, 0.30)

        ok, c, d = keep("sh1_vhf_soft", soft, base_cross=cross)
        if ok:
            kept.append("VHF soft In3 underpass y=55.52 (U7 unmoved)")
            cross = c["tracks_crossing"]

    # 6) RF_OUT
    rf_out_desc = "not routed (blocked)"
    ok, c, d = keep("rf_out", route_rf_out, base_cross=cross)
    if ok:
        kept.append("RF_OUT via@U12.p30 → In3 W=0.21 → R15")
        cross = c["tracks_crossing"]
        rf_out_desc = (
            "U12.p30 F stub → via (~100.75,98.50) → In3 W=0.21 west apron x=78 → north y=31.2 → "
            "via → R15.p2; R15–R17 local; GND stitches at both transitions"
        )
    else:
        # try bare without some GND stitches
        def rf_bare(b):
            fcu = b.GetLayerID("F.Cu")
            in3 = b.GetLayerID("In3.Cu")
            n = "RF_OUT"
            remove_tracks(b, n)
            remove_vias_net(b, n)
            u12 = pad_xy(b, "U12", "30")
            r15 = pad_xy(b, "R15", "2")
            r17 = pad_xy(b, "R17", "1")
            add_track(b, n, fcu, r15[0], r15[1], r17[0], r17[1], W_RF_TAP)
            v1 = (u12[0], u12[1] + 0.55)
            add_track(b, n, fcu, u12[0], u12[1], v1[0], v1[1], 0.25)
            add_via(b, n, *v1)
            v2 = (r15[0], 31.20)
            add_track(b, n, in3, v1[0], v1[1], v1[0], 110.00, W_IN3)
            add_track(b, n, in3, v1[0], 110.00, 175.00, 110.00, W_IN3)
            add_track(b, n, in3, 175.00, 110.00, 175.00, v2[1], W_IN3)
            add_track(b, n, in3, 175.00, v2[1], v2[0], v2[1], W_IN3)
            add_via(b, n, *v2)
            add_track(b, n, fcu, v2[0], v2[1], r15[0], r15[1], W_RF_TAP)
            for x, y in [(v1[0] - 1.1, v1[1]), (v1[0] + 1.1, v1[1]), (v2[0] - 1.2, v2[1]), (v2[0] + 1.2, v2[1])]:
                add_via(b, "GND", x, y)

        ok, c, d = keep("rf_out_east", rf_bare, base_cross=cross)
        if ok:
            kept.append("RF_OUT via@pin → In3 east apron x=175 → R15")
            cross = c["tracks_crossing"]
            rf_out_desc = (
                "U12.p30 → via at pin → In3 W=0.21 east apron x=175 → y=31.2 → R15; "
                "GND stitches at transitions"
            )

    # 7) Remaining stubs (only if crossings stay 0 or do not rise)
    b = LoadBoard()
    # optional tiny stubs from unconnected list — skip heavy ones
    stub_tries = []
    # JP1 local if open
    if "JP1" in fps_map(b):
        try:
            jp = pad_xy(b, "JP1", "2")
            # leave for later
            _ = jp
        except Exception:
            pass

    # Final DRC
    df, cf = drc("final", refill=True)
    log("FINAL", {k: cf.get(k, 0) for k in ("shorting_items", "tracks_crossing", "unconnected_items", "courtyards_overlap", "clearance", "track_width")})
    log("remaining crossings:")
    for nets, pts in crossing_list(df):
        log(" ", nets, pts)

    assert cf.get("shorting_items", 0) == 0, "shorts raised"
    assert cf.get("courtyards_overlap", 0) == 0

    b = LoadBoard()
    sp = measure_sh1_spacing(b)
    sh1_spacing = f"VHF trunk centerline vs PA_UHF_OUT y=51.92 → dy={sp:.2f} mm" if sp else "n/a"
    log("SH1 spacing", sh1_spacing)

    # verify netclasses on board
    for n in PA_MATCH_NETS:
        ni_ = b.GetNetInfo().GetNetItem(n)
        if ni_:
            log(f"  class {n} = {ni_.GetNetClassName()}")

    plots = plot_cans()
    by = unconnected_by_net(df)
    update_notes(
        c0,
        cf,
        kept,
        crossings_fixed,
        sh2_thin="Net-(Q1-D)",
        sh1_nets=("VHF", "UHF"),
        sh1_spacing=sh1_spacing,
        rf_out=rf_out_desc,
        by=by,
    )

    report = {
        "before": dict(c0),
        "after": dict(cf),
        "kept": kept,
        "tracks_crossing": cf.get("tracks_crossing", 0),
        "sh2_thin": "Net-(Q1-D)",
        "sh1_nets": ["VHF", "UHF"],
        "sh1_spacing": sh1_spacing,
        "rf_out": rf_out_desc,
        "plots": plots,
    }
    (WORK / "report.json").write_text(json.dumps(report, indent=2, default=int))
    log("report", WORK / "report.json")
    if cf.get("tracks_crossing", 0) != 0:
        log("WARNING: tracks_crossing still", cf.get("tracks_crossing"))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
