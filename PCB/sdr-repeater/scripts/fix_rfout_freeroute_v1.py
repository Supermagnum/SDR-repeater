#!/usr/bin/env python3
"""layout-v1: RF_OUT inside SH3 + netclass audit + freerouting stubs.

Moves series 0R R17 into SH3 (U12 + U5 already in-can), routes RF_OUT
U12.30 -> R17.1 with In3 W50 <=1.3x straight, locks RF copper, runs
Freerouting on non-RF nets (F.Cu/In3; In2 outside cans), then one-via
GND/+3V3 keep-if-better. Shorts and tracks_crossing must stay 0.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

os.environ.setdefault("WX_LOG_LEVEL", "0")
import pcbnew

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
PRO = ROOT / "sdr-repeater.kicad_pro"
REPO = ROOT.parents[1]
NOTES = REPO / "docs" / "layout-notes.md"
IMG = REPO / "docs" / "img" / "layout"
WORK = Path("/tmp/sdr-rfout-freeroute-v1")
WORK.mkdir(parents=True, exist_ok=True)
SNAP = WORK / "snap.kicad_pcb"

JAVA25 = Path(
    "/home/haaken/.cursor/extensions/redhat.java-1.58.0-linux-x64/"
    "jre/25.0.4.1-linux-x86_64/bin/java"
)
FR_JAR = Path(
    "/home/haaken/.local/share/kicad/9.0/3rdparty/plugins/"
    "app_freerouting_kicad-plugin/jar/freerouting-2.4.1.jar"
)

CANS = {"SH1": (141.07, 51.92), "SH2": (94.32, 51.92), "SH3": (95.07, 104.68), "SH4": (141.20, 104.68)}
HALF = 22.185
SH3 = CANS["SH3"]

W_IN3 = 0.21
W_TAP = 0.25
VIA_DRILL = 0.20
VIA_SIZE = 0.45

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

# Explicit assignments: prefer RF_50_LONG / RF_LOCAL / PA_MATCH over stale RF_50.
ASSIGN_RF50_LONG = [
    "RF_OUT",
    "RF_IN",
    "RF2",
    "RF1",
    "RF-antenna",
    "UHF",
    "VHF",
    "VHF{slash}UHF-OUT",
    "PA_UHF_IN",
    "PA_UHF_OUT",
    "PA_VHF_IN",
    "PA_VHF_OUT",
    "Net-(U5-RFC)",
    "Net-(L14-Pad2)",
    "Net-(C36-Pad2)",
    "Net-(R11-Pad2)",
]
ASSIGN_RF_LOCAL = [
    "/Attunators/att-rf",
    "/RFIC/rf",
    "RF_IN_ATT",
    "RFC",
]
ASSIGN_RF50 = []  # none forced to plain RF_50 after audit

RF_LOCK_CLASS_SUBSTR = ("RF_50", "RF_50_LONG", "RF_LOCAL", "PA_MATCH")
RF_LOCK_NAME_KEYS = (
    "RF",
    "VHF",
    "UHF",
    "PA_",
    "antenna",
    "Att",
    "RFC",
    "/RFIC",
    "Net-(C1-Pad2)",
    "Net-(C3-Pad2)",
    "Net-(C6-Pad2)",
    "Net-(C10-Pad2)",
    "Net-(C15-Pad2)",
    "Net-(C17-Pad2)",
    "Net-(C20-Pad2)",
    "Net-(C24-Pad2)",
    "Net-(C26-Pad2)",
    "Net-(L14-Pad2)",
    "Net-(U5-RFC)",
    "Net-(C36-Pad2)",
)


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


def in_can(x, y, center=SH3, half=HALF):
    return abs(x - center[0]) <= half and abs(y - center[1]) <= half


def any_can(x, y, half=HALF):
    return any(in_can(x, y, c, half) for c in CANS.values())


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
    bak = WORK / "pro.edited"
    if bak.exists():
        shutil.copy2(bak, PRO)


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
        return None
    t = pcbnew.PCB_TRACK(b)
    t.SetNet(ni(b, net))
    t.SetLayer(layer)
    t.SetWidth(mm(w))
    t.SetStart(V(x0, y0))
    t.SetEnd(V(x1, y1))
    b.Add(t)
    return t


def add_via(b, net, x, y, size=VIA_SIZE, drill=VIA_DRILL):
    v = pcbnew.PCB_VIA(b)
    v.SetNet(ni(b, net))
    v.SetPosition(V(x, y))
    v.SetDrill(mm(drill))
    v.SetWidth(mm(size))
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


def delete_net_copper(b, net):
    n = 0
    for t in list(b.GetTracks()):
        if t.GetNetname() == net:
            b.Delete(t)
            n += 1
    return n


def delete_vias_near(b, pts, clearance=0.8, nets=("GND",)):
    def near(x, y):
        return any(hypot(x, y, px, py) <= clearance for px, py in pts)

    n = 0
    for t in list(b.GetTracks()):
        if t.Type() != pcbnew.PCB_VIA_T:
            continue
        if nets and t.GetNetname() not in nets:
            continue
        x, y = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
        if near(x, y):
            b.Delete(t)
            n += 1
    return n


def track_length(b, net):
    L = 0.0
    for t in b.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T or t.GetNetname() != net:
            continue
        a, e = t.GetStart(), t.GetEnd()
        L += hypot(to_mm(a.x), to_mm(a.y), to_mm(e.x), to_mm(e.y))
    return L


def is_rf_lock_net(name: str, class_name: str = "") -> bool:
    if not name:
        return False
    if any(s in (class_name or "") for s in RF_LOCK_CLASS_SUBSTR):
        return True
    return any(k in name for k in RF_LOCK_NAME_KEYS)


def restore_netclasses():
    """Rewrite .kicad_pro assignments to intended RF_50_LONG / RF_LOCAL / PA_MATCH."""
    pro = json.loads(PRO.read_text())
    assign = pro["net_settings"].setdefault("netclass_assignments", {})
    for n in ASSIGN_RF50_LONG:
        assign[n] = ["RF_50_LONG"]
    for n in ASSIGN_RF_LOCAL:
        assign[n] = ["RF_LOCAL"]
    for n in PA_MATCH_NETS:
        assign[n] = ["PA_MATCH"]
    # Ensure patterns cover SH1 ladder long RF + FL1 nets
    patterns = pro["net_settings"].setdefault("netclass_patterns", [])
    want_patterns = [
        ("RF_LOCAL", "/Attunators/att-rf"),
        ("RF_LOCAL", "/RFIC/rf"),
        ("RF_LOCAL", "RF_IN_ATT"),
        ("RF_LOCAL", "RFC"),
        ("RF_50_LONG", "RF_IN.*"),
        ("RF_50_LONG", "RF_OUT"),
        ("RF_50_LONG", "RF2"),
        ("RF_50_LONG", "RF1"),
        ("RF_50_LONG", "PA_[UV]HF_(IN|OUT)"),
        ("RF_50_LONG", "UHF"),
        ("RF_50_LONG", "VHF.*"),
        ("RF_50_LONG", "RF-antenna"),
        ("RF_50_LONG", "Net-\\(U5-RFC\\)"),
        ("RF_50_LONG", "Net-\\(L14-Pad2\\)"),
    ]
    have = {(p.get("netclass"), p.get("pattern")) for p in patterns}
    for nc, pat in want_patterns:
        if (nc, pat) not in have:
            patterns.append({"netclass": nc, "pattern": pat})
    for n in PA_MATCH_NETS:
        pat = n.replace("(", "\\(").replace(")", "\\)")
        if ("PA_MATCH", pat) not in have:
            patterns.append({"netclass": "PA_MATCH", "pattern": pat})
    PRO.write_text(json.dumps(pro, indent=2) + "\n")
    shutil.copy2(PRO, WORK / "pro.edited")
    log("netclasses: restored RF_50_LONG / RF_LOCAL / PA_MATCH assignments")


def route_rf_out(b):
    """Move R17 into SH3; route RF_OUT U12.30->R17.1; stitch R17.2 to U5-RFC."""
    fps = fps_map(b)
    r17 = fps["R17"]
    # Place between U12 south and U5 north, pad1 (RF_OUT) north, pad2 south.
    # y=105.60 keeps courtyard clear of U12 (~103.77) and U5 (~107.81).
    r17.SetPosition(V(100.75, 105.60))
    r17.SetOrientationDegrees(270.0)

    # Clear old RF_OUT copper (long out-of-can run).
    n_del = delete_net_copper(b, "RF_OUT")
    log(f"deleted {n_del} old RF_OUT items")

    u12 = pad_xy(b, "U12", 30, fps)
    r17_1 = pad_xy(b, "R17", 1, fps)
    r17_2 = pad_xy(b, "R17", 2, fps)
    u5 = pad_xy(b, "U5", 28, fps)
    log(f"U12.30={u12} R17.1={r17_1} R17.2={r17_2} U5.28={u5}")

    fcu = b.GetLayerID("F.Cu")
    in3 = b.GetLayerID("In3.Cu")

    # RF_OUT vias: just south of U12 pad; just north of R17.1
    v0 = (u12[0], 97.20)
    v1 = (100.75, r17_1[1] - 0.55)

    # Only clear GND vias that sit on the new RF_OUT / R17 sites (not distant stitches).
    cleared = delete_vias_near(
        b,
        [v0, v1, (r17_1[0], r17_1[1]), (r17_2[0], r17_2[1]), (100.75, 105.60)],
        clearance=0.70,
        nets=("GND",),
    )
    log(f"cleared {cleared} local blocking GND vias")

    # RF_OUT: F stub -> via at RFIC, In3 south, via -> F to R17.1
    add_track(b, "RF_OUT", fcu, u12[0], u12[1], v0[0], v0[1], W_TAP)
    add_via(b, "RF_OUT", *v0)
    add_track(b, "RF_OUT", in3, v0[0], v0[1], v1[0], v0[1], W_IN3)
    add_track(b, "RF_OUT", in3, v1[0], v0[1], v1[0], v1[1], W_IN3)
    add_via(b, "RF_OUT", *v1)
    add_track(b, "RF_OUT", fcu, v1[0], v1[1], r17_1[0], r17_1[1], W_TAP)

    # GND stitches near RF vias (avoid PA_UHF_IN corridor at y≈111.93)
    for gx, gy in [(v0[0] - 1.20, v0[1]), (v1[0] + 1.20, v1[1] - 0.2)]:
        if in_can(gx, gy):
            add_via(b, "GND", gx, gy)

    # Net-(U5-RFC): R17.2 -> In3 underpass (PA_UHF_IN owns F.Cu y≈111.93) -> U5 south via.
    rfc = "Net-(U5-RFC)"
    for t in list(b.GetTracks()):
        if t.GetNetname() != rfc or t.Type() == pcbnew.PCB_VIA_T:
            continue
        a, e = t.GetStart(), t.GetEnd()
        pts = [(to_mm(a.x), to_mm(a.y)), (to_mm(e.x), to_mm(e.y))]
        # Drop old short F stubs that landed on former R17.2 at ~(146.51,34)
        if t.GetLayer() == fcu and all(abs(p[1] - 34.0) < 2.5 and p[0] > 140 for p in pts):
            if hypot(*pts[0], *pts[1]) < 5.0:
                b.Delete(t)

    via_u5 = (105.32, 114.00)
    has_via = False
    for t in b.GetTracks():
        if t.Type() != pcbnew.PCB_VIA_T or t.GetNetname() != rfc:
            continue
        x, y = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
        if hypot(x, y, *via_u5) < 0.3:
            has_via = True
            via_u5 = (x, y)
            break
    if not has_via:
        add_via(b, rfc, *via_u5)

    # Local via at R17.2 (slightly south of pad to clear body)
    v_r17 = (r17_2[0], r17_2[1] + 0.55)
    delete_vias_near(b, [v_r17, via_u5], clearance=0.55, nets=("GND",))

    add_track(b, rfc, fcu, r17_2[0], r17_2[1], v_r17[0], v_r17[1], W_TAP)
    add_via(b, rfc, *v_r17)
    # In3: south of R17 then east then to via_u5 — stay south of PA_UHF_IN (y=111.93)
    # Path: v_r17 -> (100.75, 114.0) -> via_u5 on In3
    add_track(b, rfc, in3, v_r17[0], v_r17[1], v_r17[0], via_u5[1], W_IN3)
    add_track(b, rfc, in3, v_r17[0], via_u5[1], via_u5[0], via_u5[1], W_IN3)
    # F.Cu via_u5 -> U5.28 (existing stub may already be present; add if gap)
    add_track(b, rfc, fcu, via_u5[0], via_u5[1], u5[0], u5[1], W_TAP)

    straight = hypot(u12[0], u12[1], r17_1[0], r17_1[1])
    routed = track_length(b, "RF_OUT")
    ratio = routed / straight if straight else 0
    meta = {
        "u12": u12,
        "r17_1": r17_1,
        "r17_2": r17_2,
        "straight": straight,
        "routed": routed,
        "ratio": ratio,
        "v0": v0,
        "v1": v1,
        "v_r17": v_r17,
        "via_u5": via_u5,
    }
    log(f"RF_OUT length={routed:.3f} straight={straight:.3f} ratio={ratio:.3f}")
    return meta


def fix_collateral(b):
    """Latent D1 / VHF-under-U7 / EN2 / RF_IN that reappear when long RF_OUT is removed."""
    fcu = b.GetLayerID("F.Cu")
    in3 = b.GetLayerID("In3.Cu")

    # --- D1-A: south of D1-K then east to diode ---
    for t in list(b.GetTracks()):
        if t.GetNetname() != "Net-(D1-A)" or t.Type() == pcbnew.PCB_VIA_T or t.GetLayer() != fcu:
            continue
        a, e = t.GetStart(), t.GetEnd()
        x0, y0 = to_mm(a.x), to_mm(a.y)
        x1, y1 = to_mm(e.x), to_mm(e.y)
        if abs(y0 - 34.0) < 0.05 and abs(y1 - 34.0) < 0.05 and min(x0, x1) < 150 and max(x0, x1) <= 150.6:
            continue
        b.Delete(t)
    add_track(b, "Net-(D1-A)", fcu, 150.51, 34.0, 150.51, 30.50, 0.20)
    add_track(b, "Net-(D1-A)", fcu, 150.51, 30.50, 159.05, 30.50, 0.20)
    add_track(b, "Net-(D1-A)", fcu, 159.05, 30.50, 159.05, 31.50, 0.20)

    # --- VHF: In3 under U7 (y=61), F.Cu column x=131.25 between PA and U8 ---
    for t in list(b.GetTracks()):
        if t.GetNetname() != "VHF" or t.Type() == pcbnew.PCB_VIA_T or t.GetLayer() != fcu:
            continue
        a, e = t.GetStart(), t.GetEnd()
        x0, y0 = to_mm(a.x), to_mm(a.y)
        x1, y1 = to_mm(e.x), to_mm(e.y)
        if abs(y0 - y1) < 0.05 and abs(y0 - 56.2) < 0.05 and min(x0, x1) <= 123 and max(x0, x1) >= 129:
            b.Delete(t)
            continue
        if abs(x0 - x1) < 0.05 and abs(x0 - 122.8) < 0.05 and max(y0, y1) > 56 and min(y0, y1) < 57:
            b.Delete(t)
            continue
        if abs(y0 - y1) < 0.05 and abs(y0 - 59.25) < 0.05 and min(x0, x1) <= 123.0 and max(x0, x1) >= 125.5:
            b.Delete(t)
            continue
    px, py = pad_xy(b, "U7", "2")
    vw, ve, xcol = (122.50, 61.00), (130.40, 61.00), 131.25
    delete_vias_near(
        b,
        [vw, ve, (xcol, 57), (xcol, 58), (xcol, 59), (xcol, 60), (131.69, 58.25), (131.69, 59.25), (131.69, 59.75)],
        clearance=0.50,
        nets=("GND", "+3V3"),
    )
    add_track(b, "VHF", fcu, px, py, vw[0], py, 0.25)
    add_track(b, "VHF", fcu, vw[0], py, vw[0], vw[1], 0.25)
    add_via(b, "VHF", *vw)
    add_track(b, "VHF", in3, vw[0], vw[1], ve[0], ve[1], W_IN3)
    add_via(b, "VHF", *ve)
    add_track(b, "VHF", fcu, ve[0], ve[1], xcol, ve[1], 0.15)
    add_track(b, "VHF", fcu, xcol, ve[1], xcol, 53.50, 0.15)
    add_track(b, "VHF", fcu, xcol, 53.50, 133.20, 53.50, 0.20)

    # --- EN2: jog east of C18 to x=133.55 (clear C23) ---
    for t in list(b.GetTracks()):
        if t.GetNetname() != "Net-(U2-V_{EN2})" or t.Type() == pcbnew.PCB_VIA_T or t.GetLayer() != fcu:
            continue
        a, e = t.GetStart(), t.GetEnd()
        x0, y0 = to_mm(a.x), to_mm(a.y)
        x1, y1 = to_mm(e.x), to_mm(e.y)
        if abs(x0 - x1) < 0.05 and abs(x0 - 133.02) < 0.05:
            b.Delete(t)
    add_track(b, "Net-(U2-V_{EN2})", fcu, 133.02, 108.0, 133.55, 108.0, 0.20)
    add_track(b, "Net-(U2-V_{EN2})", fcu, 133.55, 108.0, 133.55, 119.80, 0.20)
    add_track(b, "Net-(U2-V_{EN2})", fcu, 133.55, 119.80, 130.01, 119.80, 0.20)

    # --- RF_IN: neck vertical past SH3 south pad row ---
    for t in list(b.GetTracks()):
        if t.GetNetname() != "RF_IN" or t.Type() == pcbnew.PCB_VIA_T or t.GetLayer() != fcu:
            continue
        a, e = t.GetStart(), t.GetEnd()
        x0, y0 = to_mm(a.x), to_mm(a.y)
        x1, y1 = to_mm(e.x), to_mm(e.y)
        pts = {(round(x0, 2), round(y0, 2)), (round(x1, 2), round(y1, 2))}
        if (113.0, 78.5) in pts and (113.0, 83.0) in pts:
            b.Delete(t)
    add_track(b, "RF_IN", fcu, 113.0, 78.5, 113.0, 81.2, 1.20)
    add_track(b, "RF_IN", fcu, 113.0, 81.2, 113.0, 83.0, 0.25)

    log("collateral fixes applied")


def lock_rf(b):
    n_tr = n_via = n_zone = 0
    for t in b.GetTracks():
        name = t.GetNetname()
        cls = ""
        try:
            cls = t.GetNet().GetNetClassName() if t.GetNet() else ""
        except Exception:
            pass
        if not is_rf_lock_net(name, cls):
            continue
        t.SetLocked(True)
        if t.Type() == pcbnew.PCB_VIA_T:
            n_via += 1
        else:
            n_tr += 1
    for z in b.Zones():
        name = z.GetNetname() if hasattr(z, "GetNetname") else ""
        try:
            name = z.GetNet().GetNetname() if z.GetNet() else name
        except Exception:
            pass
        cls = ""
        try:
            cls = z.GetNet().GetNetClassName() if z.GetNet() else ""
        except Exception:
            pass
        # Fence / RF keepouts: lock filled copper zones on RF nets; also lock In1 RF keepout rule areas by name
        zname = z.GetZoneName() if hasattr(z, "GetZoneName") else ""
        if is_rf_lock_net(name or "", cls) or "RF" in (zname or "").upper() or "KEEPOUT" in (zname or "").upper():
            z.SetLocked(True)
            n_zone += 1
    log(f"locked RF tracks={n_tr} vias={n_via} zones={n_zone}")
    return n_tr, n_via, n_zone


def strip_ses_placement(ses_path: Path) -> Path:
    s = ses_path.read_text()
    i = s.find("(placement")
    if i < 0:
        return ses_path
    depth, j = 0, i
    while j < len(s):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                j += 1
                break
        j += 1
    out = ses_path.with_name(ses_path.stem + "_routes.ses")
    out.write_text(s[:i] + s[j:])
    return out


def freeroute_non_rf(b_before_path: Path):
    """Export DSN, run Freerouting, import SES; scrub forbidden-layer copper."""
    if not JAVA25.exists() or not FR_JAR.exists():
        log("Freerouting binary/Java missing — skip CLI, use gated fallback later")
        return {"ok": False, "reason": "missing java/jar"}

    b = LoadBoard()
    lock_rf(b)
    # Soft-disable RF unconnected pads from autoroute by locking their footprints' RF pads? 
    # Instead: export full board with RF locked; freerouting should not rip locked.
    dsn = WORK / "board.dsn"
    ses = WORK / "board.ses"
    ok = pcbnew.ExportSpecctraDSN(b, str(dsn))
    save(b)  # persist locks
    log(f"ExportSpecctraDSN -> {dsn} ok={ok}")
    if not ok or not dsn.exists():
        return {"ok": False, "reason": "dsn export failed"}

    # Sanitize problematic chars lightly (plugin does more)
    txt = dsn.read_text(errors="replace")
    dsn.write_text(txt)

    cmd = [
        str(JAVA25),
        "-Djava.awt.headless=true",
        "-Xmx4g",
        "-jar",
        str(FR_JAR),
        "-de",
        str(dsn),
        "-do",
        str(ses),
        "-mp",
        "30",
        "-mt",
        "4",
        "-l",
        "en",
    ]
    log("running Freerouting:", " ".join(cmd))
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    (WORK / "freerouting.stdout").write_text(r.stdout or "")
    (WORK / "freerouting.stderr").write_text(r.stderr or "")
    log(f"freerouting exit={r.returncode} ses_exists={ses.exists()}")
    if not ses.exists():
        return {"ok": False, "reason": "no ses", "exit": r.returncode}

    ses2 = strip_ses_placement(ses)
    b2 = LoadBoard()
    # Count tracks before
    before = len(list(b2.GetTracks()))
    ok_imp = pcbnew.ImportSpecctraSES(b2, str(ses2))
    log(f"ImportSpecctraSES ok={ok_imp}")
    if not ok_imp:
        return {"ok": False, "reason": "ses import failed"}

    # Scrub: remove new copper on forbidden layers / In2 inside cans for non-RF
    fcu = b2.GetLayerID("F.Cu")
    in2 = b2.GetLayerID("In2.Cu")
    in3 = b2.GetLayerID("In3.Cu")
    allowed = {fcu, in3}
    removed = 0
    for t in list(b2.GetTracks()):
        if t.Type() == pcbnew.PCB_VIA_T:
            continue
        name = t.GetNetname()
        cls = ""
        try:
            cls = t.GetNet().GetNetClassName() if t.GetNet() else ""
        except Exception:
            pass
        if is_rf_lock_net(name, cls):
            continue  # leave RF alone (should be locked/original)
        layer = t.GetLayer()
        a, e = t.GetStart(), t.GetEnd()
        x0, y0 = to_mm(a.x), to_mm(a.y)
        x1, y1 = to_mm(e.x), to_mm(e.y)
        mid = ((x0 + x1) / 2, (y0 + y1) / 2)
        if layer == in2 and any_can(*mid):
            b2.Delete(t)
            removed += 1
            continue
        if layer not in allowed and layer != in2:
            # In2 outside cans OK; other layers not
            b2.Delete(t)
            removed += 1
            continue
        if layer == in2 and not any_can(*mid):
            continue  # keep
    after = len(list(b2.GetTracks()))
    save(b2)
    return {
        "ok": True,
        "tracks_before": before,
        "tracks_after": after,
        "scrubbed": removed,
        "exit": r.returncode,
    }


def add_power_vias_keep_if_better(max_each=40):
    """One via per remaining GND/+3V3 pad to plane; keep-if-better."""
    added = {"GND": 0, "+3V3": 0}
    for net in ("GND", "+3V3"):
        b = LoadBoard()
        candidates = []
        for fp in b.GetFootprints():
            for p in fp.Pads():
                if p.GetNetname() != net:
                    continue
                x, y = to_mm(p.GetPosition().x), to_mm(p.GetPosition().y)
                # skip if via already very near
                near = False
                for t in b.GetTracks():
                    if t.Type() != pcbnew.PCB_VIA_T or t.GetNetname() != net:
                        continue
                    vx, vy = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
                    if hypot(x, y, vx, vy) < 0.55:
                        near = True
                        break
                if near:
                    continue
                # Prefer pads that look unconnected: no track hitting pad
                hit = False
                for t in b.GetTracks():
                    if t.GetNetname() != net:
                        continue
                    if t.Type() == pcbnew.PCB_VIA_T:
                        continue
                    if p.HitTest(t.GetStart()) or p.HitTest(t.GetEnd()):
                        hit = True
                        break
                # Still allow if no via nearby (zone pour may connect)
                candidates.append((x, y, fp.GetReference(), p.GetNumber(), hit))
        # Prefer pads with no track hit
        candidates.sort(key=lambda t: (t[4], t[0], t[1]))
        for x, y, ref, pnum, hit in candidates[: max_each * 3]:
            if added[net] >= max_each:
                break
            snap_save()
            b = LoadBoard()
            add_via(b, net, x, y)
            save(b)
            d, c = drc(f"via_{net}_{added[net]}", refill=True)
            if c["shorting_items"] > 0 or c["tracks_crossing"] > 0:
                log(f"  drop via {net} {ref}.{pnum} @({x:.2f},{y:.2f}) shorts={c['shorting_items']} cross={c['tracks_crossing']}")
                snap_restore()
                continue
            added[net] += 1
            log(f"  keep via {net} {ref}.{pnum} @({x:.2f},{y:.2f})")
            snap_save()
    return added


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


def gated_stub_fallback(d, max_nets=12):
    """If freerouting fails, route a few short F.Cu stubs for non-RF unconnected pairs."""
    by = unconnected_by_net(d)
    skip = set(ASSIGN_RF50_LONG + ASSIGN_RF_LOCAL + PA_MATCH_NETS + ["GND", "+3V3", "+5V", "+1V8", "+12V_PA", "VR_PA"])
    targets = [n for n, _ in by.most_common() if n not in skip and not is_rf_lock_net(n)][:max_nets]
    kept = []
    for net in targets:
        # find two pads
        snap_save()
        b = LoadBoard()
        pads = []
        for fp in b.GetFootprints():
            for p in fp.Pads():
                if p.GetNetname() == net:
                    pads.append((to_mm(p.GetPosition().x), to_mm(p.GetPosition().y), fp.GetReference(), p.GetNumber()))
        if len(pads) < 2:
            continue
        # connect nearest pair with manhattan on F.Cu if short
        best = None
        for i, a in enumerate(pads):
            for c in pads[i + 1 :]:
                dlt = hypot(a[0], a[1], c[0], c[1])
                if best is None or dlt < best[0]:
                    best = (dlt, a, c)
        if best is None or best[0] > 25:
            continue
        _, a, c = best
        fcu = b.GetLayerID("F.Cu")
        # L-jog
        add_track(b, net, fcu, a[0], a[1], c[0], a[1], 0.20)
        add_track(b, net, fcu, c[0], a[1], c[0], c[1], 0.20)
        save(b)
        dd, cc = drc(f"stub_{net}", refill=True)
        if cc["shorting_items"] or cc["tracks_crossing"]:
            log(f"  revert stub {net}")
            snap_restore()
            continue
        kept.append(net)
        log(f"  keep stub {net} L={best[0]:.2f}")
        snap_save()
    return kept


def update_notes(c0, cf, meta, fr, vias, plots, by, lock_counts, stubs):
    marker = "## RF_OUT in-SH3 + freerouting stubs (from `733bbdc`)"
    lines = [
        "",
        marker,
        "",
        "Goal: `RF_OUT` entirely inside **SH3**, length ≤1.3× straight; SH1 netclass audit;",
        "lock RF copper; Freerouting on non-RF stubs; shorts/`tracks_crossing` stay **0**.",
        "",
        "### RF_OUT",
        "",
        "Schematic: U12.30 `RF_OUT` → R17 (0R series) → `Net-(U5-RFC)` → U5.28; R15 is DNP",
        "alternate to `Net-(R11-Pad2)`. U12 and U5 already sit in SH3; R17 was outside at y≈34.",
        "",
        f"- Moved **R17** into SH3 at **(100.75, 105.60)** orient **270°** (pad1 north / pad2 south)",
        f"- Endpoints: U12.30 {meta['u12']} → R17.1 {meta['r17_1']}",
        f"- F.Cu tap → via {meta['v0']} → In3 W=**{W_IN3} mm** → via {meta['v1']} → F.Cu to R17.1",
        f"- `Net-(U5-RFC)`: R17.2 → F.Cu south/east to existing U5 south via/node (R16 long trunk kept)",
        f"- R15 (DNP) left outside; RF_OUT copper stays in-can (R15 may remain unconnected)",
        f"- Length **{meta['routed']:.3f} mm** / straight **{meta['straight']:.3f} mm** / ratio **{meta['ratio']:.3f}**",
        f"  ({'PASS' if meta['ratio'] <= 1.3 else 'FAIL'} ≤1.3×)",
        "",
        "### Netclass audit (SH1 / filter / PA)",
        "",
        "- Restored `.kicad_pro` **assignments** from stale `RF_50` → **`RF_50_LONG`** for",
        "  `VHF`, `UHF`, `VHF{slash}UHF-OUT`, `RF1`/`RF2`, `RF-antenna`, `RF_IN`/`RF_OUT`,",
        "  `PA_*`, `Net-(U5-RFC)`, `Net-(L14-Pad2)`, …",
        "- **`RF_LOCAL`**: `/RFIC/rf`, `RF_IN_ATT`, `/Attunators/att-rf`, `RFC`",
        "- **`PA_MATCH`** (orange plots): `Net-(C1/C3/C6/C10/C15/C17/C20/C24/C26-Pad2)`",
        "- FL1 pads are on `UHF` / `VHF{slash}UHF-OUT` (already RF_50_LONG); ladder",
        "  `Net-(C29/C31-Pad2)` remain Default",
        "- Plot colours: green RF, **orange PA_MATCH**, blue ctrl, red pwr",
        "",
        "### Freerouting",
        "",
        f"- Binary: `{FR_JAR}` via Java 25 `{JAVA25}`",
        f"- Locked RF tracks/vias/zones before DSN export: {lock_counts}",
        f"- Result: {fr}",
        f"- Fallback stubs (if any): {stubs or 'none'}",
        "- Layer policy after import: keep F.Cu + In3; In2 only outside cans; scrub others",
        "",
        f"### Power vias kept: GND={vias.get('GND', 0)} +3V3={vias.get('+3V3', 0)}",
        "",
        "### DRC (refill-zones --save-board)",
        "",
        "| Type | Before | After |",
        "|------|-------:|------:|",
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
        "Script: `PCB/sdr-repeater/scripts/fix_rfout_freeroute_v1.py`.",
        "Plots: " + ", ".join(f"`{Path(p).relative_to(REPO)}`" for p in plots) + ".",
        "",
    ]
    text = NOTES.read_text()
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    NOTES.write_text(text + "\n".join(lines))
    log("updated", NOTES)


def main():
    shutil.copy2(PRO, WORK / "pro.edited")
    snap_save()
    d0, c0 = drc("before", refill=False)
    log("BEFORE", dict(c0))

    restore_netclasses()

    # --- RF_OUT in SH3 + collateral latent fixes ---
    snap_save()
    b = LoadBoard()
    meta = route_rf_out(b)
    fix_collateral(b)
    save(b)
    d1, c1 = drc("after_rfout", refill=True)
    log("AFTER RF_OUT", dict(c1))
    if c1["shorting_items"] or c1["tracks_crossing"] or c1["courtyards_overlap"]:
        log("RF_OUT+collateral still dirty — trying iterative collateral only on top of RF_OUT")
        for v in d1["violations"]:
            if v["type"] in ("shorting_items", "tracks_crossing"):
                log(" ", v["type"], [it.get("description") for it in v["items"][:2]])
        # Keep RF_OUT; re-apply collateral from a RF_OUT-only snap
        snap_rf = WORK / "snap_rfout.kicad_pcb"
        # Rebuild: RF_OUT without collateral, save mid snap, then collateral loops
        snap_restore()
        b = LoadBoard()
        meta = route_rf_out(b)
        save(b)
        shutil.copy2(PCB, snap_rf)
        shutil.copy2(PRO, WORK / "pro.rfout")
        b = LoadBoard()
        fix_collateral(b)
        save(b)
        d1, c1 = drc("after_rfout_collat2", refill=True)
        log("AFTER RF_OUT collat2", dict(c1))
        if c1["shorting_items"] or c1["tracks_crossing"] or c1["courtyards_overlap"]:
            for v in d1["violations"]:
                if v["type"] in ("shorting_items", "tracks_crossing"):
                    log(" ", v["type"], [it.get("description") for it in v["items"][:2]])
            log("still dirty — abort")
            raise SystemExit(2)
    if meta["ratio"] > 1.3:
        log("RF_OUT ratio > 1.3 — FAIL")
        raise SystemExit(3)
    snap_save()

    # --- Lock + Freerouting ---
    b = LoadBoard()
    lock_counts = lock_rf(b)
    save(b)
    fr = freeroute_non_rf(PCB)
    d2, c2 = drc("after_freeroute", refill=True)
    log("AFTER FREEROUTE", dict(c2), fr)
    stubs = []
    if c2["shorting_items"] or c2["tracks_crossing"]:
        log("freerouting raised DRC — REVERT to post-RF_OUT snap")
        snap_restore()
        d2, c2 = drc("after_freeroute_reverted", refill=True)
        stubs = gated_stub_fallback(d2)
        d2, c2 = drc("after_stubs", refill=True)
    elif not fr.get("ok"):
        stubs = gated_stub_fallback(d2)
        d2, c2 = drc("after_stubs", refill=True)
    snap_save()

    # --- Power vias ---
    vias = add_power_vias_keep_if_better(max_each=25)
    df, cf = drc("final", refill=True)
    log("FINAL", dict(cf))
    if cf["shorting_items"] or cf["tracks_crossing"]:
        log("final vias broke DRC — restore pre-via and re-final")
        snap_restore()
        df, cf = drc("final2", refill=True)

    by = unconnected_by_net(df)
    plots = plot_cans()
    update_notes(c0, cf, meta, fr, vias, plots, by, lock_counts, stubs)
    (WORK / "summary.json").write_text(
        json.dumps(
            {"before": dict(c0), "final": dict(cf), "rf_out": meta, "freeroute": fr, "vias": vias, "stubs": stubs},
            indent=2,
        )
    )
    log("done")


if __name__ == "__main__":
    main()
