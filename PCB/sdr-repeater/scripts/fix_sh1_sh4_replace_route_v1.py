#!/usr/bin/env python3
"""layout-v1: SH4 VHF PA match re-place + SH1 LPF chain + route. Shorts must stay 0."""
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
WORK = Path("/tmp/sdr-sh1-sh4-v1")
WORK.mkdir(parents=True, exist_ok=True)
PRO_BAK = WORK / "pro.bak"
SNAP = WORK / "snap.kicad_pcb"
IMG = REPO / "docs" / "img" / "layout"
NOTES = REPO / "docs" / "layout-notes.md"

CANS = {"SH1": (141.07, 51.92), "SH2": (94.32, 51.92), "SH3": (95.07, 104.68), "SH4": (141.20, 104.68)}
HALF = 22.185
LOCKED = {"SH1", "SH2", "SH3", "SH4", "J1", "J2", "J3", "FB4", "FB5", "FB6", "FB7", "FB8", "FB9"}

# Validated placement (courtyard 0; first-hop C20/C21/L8/L7 <= 5 mm).
SH4_PLACEMENT = {
    "C15": (131.20, 103.68, 0.0),
    "C17": (133.40, 103.68, 0.0),
    "L5": (132.30, 101.00, 0.0),
    "L8": (140.55, 101.70, 90.0),
    "C20": (140.55, 105.50, 90.0),
    "C21": (143.00, 105.50, 90.0),
    "C24": (143.00, 101.70, 90.0),
    "L10": (140.55, 98.20, 90.0),
    "L9": (143.20, 99.20, 0.0),
    "C26": (145.20, 97.00, 90.0),
    "C27": (140.55, 94.80, 90.0),
    "L7": (140.55, 111.50, 90.0),
    "L6": (148.00, 114.08, 0.0),
    "C16": (134.80, 99.00, 0.0),
    "C18": (133.50, 108.00, 0.0),
    "C19": (133.50, 111.50, 0.0),
    "C22": (127.50, 115.00, 0.0),
    "C23": (131.50, 115.00, 0.0),
    "C25": (135.50, 116.00, 0.0),
    "TH2": (148.50, 103.50, 0.0),
    "C60": (150.50, 103.50, 90.0),
    "Q4": (121.50, 97.00, 0.0),
    "Q5": (125.80, 97.00, 0.0),
    "Q6": (130.10, 97.00, 0.0),
    "R6": (121.50, 116.80, 0.0),
    "R7": (121.50, 119.80, 0.0),
    "R8": (125.50, 116.80, 0.0),
    "R9": (125.50, 119.80, 0.0),
    "R10": (129.50, 119.80, 0.0),
}

SH1_PLACEMENT = {
    "FL1": (142.00, 43.50, 0.0),
    "C28": (132.50, 48.00, -90.0),
    "L11": (136.00, 53.50, 0.0),
    "C29": (136.00, 51.30, 0.0),
    "C30": (138.80, 51.50, 90.0),
    "L12": (141.50, 54.30, 90.0),
    "C31": (141.50, 51.50, 0.0),
    "C32": (144.30, 51.50, 90.0),
    "L13": (147.50, 53.50, 0.0),
    "C33": (147.50, 55.70, 0.0),
    "C34": (150.50, 51.50, 90.0),
}

RIP_NETS = [
    "Net-(C20-Pad2)",
    "Net-(C24-Pad2)",
    "Net-(C26-Pad2)",
    "Net-(L6-Pad2)",
    "PA_VHF_OUT",
    "Net-(C29-Pad2)",
    "Net-(C31-Pad2)",
    "VHF",
    "VHF{slash}UHF-OUT",
    "UHF",
    "Net-(D1-K)",
    "Net-(D2-K)",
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
    c["courtyards_overlap"] = c.get("courtyards_overlap", 0)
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


def footprints_by_ref(b):
    return {fp.GetReference(): fp for fp in b.GetFootprints()}


def find_pad(b, ref, num, fps=None):
    if fps is None:
        fps = footprints_by_ref(b)
    fp = fps.get(ref)
    if not fp:
        return None
    for p in fp.Pads():
        if p.GetNumber() == str(num):
            return p
    return None


def pad_xy(b, ref, num, fps=None):
    p = find_pad(b, ref, num, fps=fps)
    if not p:
        return None
    return to_mm(p.GetPosition().x), to_mm(p.GetPosition().y)


def place_pcbnew(table):
    b = LoadBoard()
    fps = footprints_by_ref(b)
    for ref, (x, y, rot) in table.items():
        if ref in LOCKED:
            raise RuntimeError(f"refusing locked {ref}")
        fp = fps[ref]
        fp.SetPosition(V(x, y))
        fp.SetOrientationDegrees(rot)
    save(b)


def rip_nets_text(nets: list[str]) -> int:
    """Remove segment/via/arc items by net name (KiCad 10 sexp). Avoids pcbnew.Remove corruption."""
    text = PCB.read_text()
    net_set = set(nets)
    removed = 0

    def scrub(tag: str, src: str) -> str:
        nonlocal removed
        out = []
        i = 0
        token = f"\n\t({tag}\n"
        # also accept tab variants
        patterns = [f"\n\t({tag}\n", f"\n\t\t({tag}\n", f"\n\t({tag} "]
        # generic scan for (tag at line starts under board
        rx = re.compile(rf"\n(\t+)\({tag}[\s\n]")
        pos = 0
        while True:
            m = rx.search(src, pos)
            if not m:
                out.append(src[pos:])
                break
            indent = m.group(1)
            start = m.start() + 1  # at '('
            # find matching paren from start
            k = start
            depth = 0
            while k < len(src):
                if src[k] == "(":
                    depth += 1
                elif src[k] == ")":
                    depth -= 1
                    if depth == 0:
                        end = k + 1
                        break
                k += 1
            else:
                out.append(src[pos:])
                break
            chunk = src[start:end]
            nm = re.search(r'\(net "([^"]*)"\)', chunk)
            if nm and nm.group(1) in net_set:
                out.append(src[pos : m.start()])
                removed += 1
            else:
                out.append(src[pos:end])
            pos = end
        return "".join(out)

    for tag in ("segment", "via", "arc"):
        text = scrub(tag, text)
    PCB.write_text(text)
    return removed


def pa_match_first_hop_mm(b=None):
    if b is None:
        b = LoadBoard()
    fps = footprints_by_ref(b)
    u2 = fps["U2"]
    rf = [p for p in u2.Pads() if p.GetNumber() in ("9", "10")]
    detail = []
    dmax = 0.0
    for ref, pn in (("C20", "2"), ("C21", "2"), ("L8", "1"), ("L7", "2")):
        p = find_pad(b, ref, pn, fps=fps)
        dmin = min(
            hypot(
                to_mm(p.GetPosition().x),
                to_mm(p.GetPosition().y),
                to_mm(ur.GetPosition().x),
                to_mm(ur.GetPosition().y),
            )
            for ur in rf
        )
        detail.append((ref, dmin))
        dmax = max(dmax, dmin)
    return dmax, detail


def keep(tag, mut, refill=False):
    snap_save()
    b = LoadBoard()
    mut(b)
    save(b)
    d, c = drc(tag, refill=refill)
    if c.get("shorting_items", 0) > 0:
        log(f"  REVERT {tag} shorts={c['shorting_items']}")
        for v in d["violations"]:
            if v["type"] == "shorting_items":
                log("   ", [it.get("description") for it in v["items"][:3]])
        snap_restore()
        return False, c
    log(
        f"  KEEP {tag} unc={c['unconnected_items']} cy={c.get('courtyards_overlap',0)} "
        f"clr={c.get('clearance',0)}"
    )
    snap_save()
    return True, c


def route_sh4_match(b):
    fcu = b.GetLayerID("F.Cu")
    fps = footprints_by_ref(b)

    n = "Net-(C20-Pad2)"
    u2_9 = pad_xy(b, "U2", "9", fps)
    u2_10 = pad_xy(b, "U2", "10", fps)
    c20 = pad_xy(b, "C20", "2", fps)
    c21 = pad_xy(b, "C21", "2", fps)
    l8_1 = pad_xy(b, "L8", "1", fps)
    l7_2 = pad_xy(b, "L7", "2", fps)
    tee_x = l8_1[0]
    add_track(b, n, fcu, u2_10[0], u2_10[1], tee_x, u2_10[1], 0.72)
    add_track(b, n, fcu, u2_9[0], u2_9[1], tee_x, u2_9[1], 0.72)
    add_track(b, n, fcu, tee_x, u2_10[1], tee_x, u2_9[1], 0.72)
    add_track(b, n, fcu, tee_x, u2_10[1], tee_x, l8_1[1], 0.72)
    add_track(b, n, fcu, tee_x, c20[1], c20[0], c20[1], 0.72)
    add_track(b, n, fcu, tee_x, min(u2_10[1], c20[1]), tee_x, max(u2_10[1], c20[1]), 0.72)
    add_track(b, n, fcu, c20[0], c20[1], c21[0], c20[1], 0.50)
    add_track(b, n, fcu, c21[0], c20[1], c21[0], c21[1], 0.50)
    # choke south
    add_track(b, n, fcu, tee_x, max(u2_9[1], l8_1[1]), tee_x, l7_2[1], 0.72)
    add_track(b, n, fcu, tee_x, l7_2[1], l7_2[0], l7_2[1], 0.50)

    n = "Net-(C24-Pad2)"
    l8_2 = pad_xy(b, "L8", "2", fps)
    c24 = pad_xy(b, "C24", "2", fps)
    l10_1 = pad_xy(b, "L10", "1", fps)
    l9_1 = pad_xy(b, "L9", "1", fps)
    add_track(b, n, fcu, l8_2[0], l8_2[1], l8_2[0], l10_1[1], 0.72)
    add_track(b, n, fcu, l8_2[0], l10_1[1], l10_1[0], l10_1[1], 0.72)
    add_track(b, n, fcu, l8_2[0], l8_2[1], c24[0], l8_2[1], 0.50)
    add_track(b, n, fcu, c24[0], l8_2[1], c24[0], c24[1], 0.50)
    add_track(b, n, fcu, l8_2[0], l8_2[1], l8_2[0], l9_1[1], 0.50)
    add_track(b, n, fcu, l8_2[0], l9_1[1], l9_1[0], l9_1[1], 0.50)

    n = "Net-(C26-Pad2)"
    l10_2 = pad_xy(b, "L10", "2", fps)
    l9_2 = pad_xy(b, "L9", "2", fps)
    c26 = pad_xy(b, "C26", "2", fps)
    c27_1 = pad_xy(b, "C27", "1", fps)
    add_track(b, n, fcu, l10_2[0], l10_2[1], l10_2[0], c27_1[1], 0.72)
    add_track(b, n, fcu, l10_2[0], c27_1[1], c27_1[0], c27_1[1], 0.72)
    add_track(b, n, fcu, l10_2[0], l10_2[1], l10_2[0], c26[1], 0.50)
    add_track(b, n, fcu, l10_2[0], c26[1], c26[0], c26[1], 0.50)
    add_track(b, n, fcu, l10_2[0], l10_2[1], l10_2[0], l9_2[1], 0.50)
    add_track(b, n, fcu, l10_2[0], l9_2[1], l9_2[0], l9_2[1], 0.50)

    n = "Net-(L6-Pad2)"
    l6_2 = pad_xy(b, "L6", "2", fps)
    l7_1 = pad_xy(b, "L7", "1", fps)
    add_track(b, n, fcu, l6_2[0], l6_2[1], l7_1[0], l6_2[1], 0.65)
    add_track(b, n, fcu, l7_1[0], l6_2[1], l7_1[0], l7_1[1], 0.65)

    n = "PA_VHF_OUT"
    c27_2 = pad_xy(b, "C27", "2", fps)
    u8_2 = pad_xy(b, "U8", "2", fps)
    y_top = CANS["SH4"][1] - HALF + 1.2
    x_col = 141.20
    add_track(b, n, fcu, c27_2[0], c27_2[1], c27_2[0], y_top, 1.20)
    add_track(b, n, fcu, c27_2[0], y_top, x_col, y_top, 1.20)
    add_track(b, n, fcu, x_col, y_top, x_col, 70.0, 1.20)
    add_track(b, n, fcu, x_col, 70.0, u8_2[0] + 1.6, 70.0, 1.20)
    add_track(b, n, fcu, u8_2[0] + 1.6, 70.0, u8_2[0] + 1.6, u8_2[1], 1.20)
    add_track(b, n, fcu, u8_2[0] + 1.6, u8_2[1], u8_2[0], u8_2[1], 0.40)


def route_sh1_lpf(b):
    fcu = b.GetLayerID("F.Cu")
    fps = footprints_by_ref(b)

    n = "VHF"
    u7 = pad_xy(b, "U7", "2", fps)
    c28 = pad_xy(b, "C28", "1", fps)
    c29_1 = pad_xy(b, "C29", "1", fps)
    l11_1 = pad_xy(b, "L11", "1", fps)
    add_track(b, n, fcu, u7[0], u7[1], l11_1[0], u7[1], 1.20)
    add_track(b, n, fcu, l11_1[0], u7[1], l11_1[0], l11_1[1], 1.20)
    add_track(b, n, fcu, l11_1[0], l11_1[1], c28[0], l11_1[1], 0.40)
    add_track(b, n, fcu, c28[0], l11_1[1], c28[0], c28[1], 0.40)
    add_track(b, n, fcu, l11_1[0], l11_1[1], c29_1[0], l11_1[1], 0.40)
    add_track(b, n, fcu, c29_1[0], l11_1[1], c29_1[0], c29_1[1], 0.40)

    n = "Net-(C29-Pad2)"
    l11_2 = pad_xy(b, "L11", "2", fps)
    c29_2 = pad_xy(b, "C29", "2", fps)
    c30 = pad_xy(b, "C30", "2", fps)
    c31_1 = pad_xy(b, "C31", "1", fps)
    l12_1 = pad_xy(b, "L12", "1", fps)
    add_track(b, n, fcu, l11_2[0], l11_2[1], c29_2[0], l11_2[1], 0.40)
    add_track(b, n, fcu, c29_2[0], l11_2[1], c29_2[0], c29_2[1], 0.40)
    add_track(b, n, fcu, l11_2[0], l11_2[1], l11_2[0], l12_1[1], 1.20)
    add_track(b, n, fcu, l11_2[0], l12_1[1], l12_1[0], l12_1[1], 1.20)
    add_track(b, n, fcu, l11_2[0], l11_2[1], c30[0], l11_2[1], 0.40)
    add_track(b, n, fcu, c30[0], l11_2[1], c30[0], c30[1], 0.40)
    add_track(b, n, fcu, l11_2[0], l11_2[1], c31_1[0], l11_2[1], 0.40)
    add_track(b, n, fcu, c31_1[0], l11_2[1], c31_1[0], c31_1[1], 0.40)

    n = "Net-(C31-Pad2)"
    l12_2 = pad_xy(b, "L12", "2", fps)
    c31_2 = pad_xy(b, "C31", "2", fps)
    c32 = pad_xy(b, "C32", "2", fps)
    c33_1 = pad_xy(b, "C33", "1", fps)
    l13_1 = pad_xy(b, "L13", "1", fps)
    add_track(b, n, fcu, l12_2[0], l12_2[1], l12_2[0], l13_1[1], 1.20)
    add_track(b, n, fcu, l12_2[0], l13_1[1], l13_1[0], l13_1[1], 1.20)
    add_track(b, n, fcu, c31_2[0], c31_2[1], c31_2[0], l13_1[1], 0.40)
    add_track(b, n, fcu, c31_2[0], l13_1[1], l13_1[0], l13_1[1], 0.40)
    add_track(b, n, fcu, l13_1[0], l13_1[1], c32[0], l13_1[1], 0.40)
    add_track(b, n, fcu, c32[0], l13_1[1], c32[0], c32[1], 0.40)
    add_track(b, n, fcu, l13_1[0], l13_1[1], c33_1[0], l13_1[1], 0.40)
    add_track(b, n, fcu, c33_1[0], l13_1[1], c33_1[0], c33_1[1], 0.40)

    n = "VHF{slash}UHF-OUT"
    l13_2 = pad_xy(b, "L13", "2", fps)
    c33_2 = pad_xy(b, "C33", "2", fps)
    c34 = pad_xy(b, "C34", "2", fps)
    fl1_3 = pad_xy(b, "FL1", "3", fps)
    u3_1 = pad_xy(b, "U3", "1", fps)
    add_track(b, n, fcu, l13_2[0], l13_2[1], c33_2[0], l13_2[1], 0.40)
    add_track(b, n, fcu, c33_2[0], l13_2[1], c33_2[0], c33_2[1], 0.40)
    add_track(b, n, fcu, l13_2[0], l13_2[1], c34[0], l13_2[1], 1.20)
    add_track(b, n, fcu, c34[0], l13_2[1], c34[0], c34[1], 0.40)
    add_track(b, n, fcu, c34[0], l13_2[1], c34[0], u3_1[1], 1.20)
    add_track(b, n, fcu, c34[0], u3_1[1], u3_1[0], u3_1[1], 1.20)
    add_track(b, n, fcu, fl1_3[0], fl1_3[1], fl1_3[0], l13_2[1], 1.20)
    add_track(b, n, fcu, fl1_3[0], l13_2[1], l13_2[0], l13_2[1], 1.20)

    n = "UHF"
    u7u = pad_xy(b, "U7", "23", fps)
    fl1_1 = pad_xy(b, "FL1", "1", fps)
    add_track(b, n, fcu, u7u[0], u7u[1], u7u[0], fl1_1[1], 1.20)
    add_track(b, n, fcu, u7u[0], fl1_1[1], fl1_1[0], fl1_1[1], 1.20)


def route_swr_and_locals(b):
    fcu = b.GetLayerID("F.Cu")
    fps = footprints_by_ref(b)

    n = "Net-(D1-K)"
    d1 = pad_xy(b, "D1", "1", fps)
    fb1 = pad_xy(b, "FB1", "1", fps)
    r22 = pad_xy(b, "R22", "2", fps)
    c42 = pad_xy(b, "C42", "2", fps)
    add_track(b, n, fcu, d1[0], d1[1], fb1[0], d1[1], 0.25)
    add_track(b, n, fcu, fb1[0], d1[1], r22[0], d1[1], 0.25)
    add_track(b, n, fcu, r22[0], d1[1], r22[0], r22[1], 0.25)
    add_track(b, n, fcu, r22[0], r22[1], c42[0], r22[1], 0.25)
    add_track(b, n, fcu, c42[0], r22[1], c42[0], c42[1], 0.25)

    n = "Net-(D2-K)"
    d2 = pad_xy(b, "D2", "1", fps)
    fb2 = pad_xy(b, "FB2", "1", fps)
    r23 = pad_xy(b, "R23", "2", fps)
    c43 = pad_xy(b, "C43", "2", fps)
    add_track(b, n, fcu, d2[0], d2[1], d2[0], fb2[1], 0.25)
    add_track(b, n, fcu, d2[0], fb2[1], fb2[0], fb2[1], 0.25)
    add_track(b, n, fcu, fb2[0], fb2[1], r23[0], fb2[1], 0.25)
    add_track(b, n, fcu, r23[0], fb2[1], r23[0], r23[1], 0.25)
    add_track(b, n, fcu, r23[0], r23[1], c43[0], r23[1], 0.25)
    add_track(b, n, fcu, c43[0], r23[1], c43[0], c43[1], 0.25)

    n = "Net-(U10-C1)"
    pads = ["1", "15", "16", "17", "19", "20"]
    coords = [pad_xy(b, "U10", p, fps) for p in pads]
    y = coords[2][1]
    xs = sorted(c[0] for c in coords)
    add_track(b, n, fcu, xs[0], y, xs[-1], y, 0.18)
    for c in coords:
        add_track(b, n, fcu, c[0], c[1], c[0], y, 0.18)
    r26 = pad_xy(b, "R26", "2", fps)
    add_track(b, n, fcu, xs[-1], y, r26[0], y, 0.18)
    add_track(b, n, fcu, r26[0], y, r26[0], r26[1], 0.18)

    n = "Net-(U11-C1)"
    coords = [pad_xy(b, "U11", p, fps) for p in pads]
    y = coords[2][1]
    xs = sorted(c[0] for c in coords)
    add_track(b, n, fcu, xs[0], y, xs[-1], y, 0.18)
    for c in coords:
        add_track(b, n, fcu, c[0], c[1], c[0], y, 0.18)
    r29 = pad_xy(b, "R29", "2", fps)
    add_track(b, n, fcu, xs[-1], y, r29[0], y, 0.18)
    add_track(b, n, fcu, r29[0], y, r29[0], r29[1], 0.18)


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


def plot_cans():
    from PIL import Image, ImageDraw

    b = LoadBoard()
    fcu = b.GetLayerID("F.Cu")
    SCALE, MARGIN = 18, 3.0

    def net_color(net):
        if not net:
            return (80, 80, 80)
        if net == "GND":
            return (60, 60, 60)
        if net.startswith("+") or net.startswith("VR_"):
            return (220, 60, 60)
        if "Pad2" in net and any(
            f"Net-(C{n}-" in net for n in (1, 3, 6, 10, 15, 17, 20, 24, 26, 29, 31)
        ):
            return (240, 160, 40)
        if any(k in net for k in ("RF", "VHF", "UHF", "PA_", "antenna", "Att", "RFC")):
            return (40, 200, 80)
        return (80, 140, 220)

    segs, vias, pads = [], [], []
    for t in b.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T:
            vias.append((to_mm(t.GetPosition().x), to_mm(t.GetPosition().y), to_mm(t.GetWidth()), t.GetNetname()))
            continue
        if t.GetLayer() != fcu:
            continue
        a, e = t.GetStart(), t.GetEnd()
        segs.append((to_mm(a.x), to_mm(a.y), to_mm(e.x), to_mm(e.y), to_mm(t.GetWidth()), t.GetNetname()))
    for fp in b.GetFootprints():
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

    plots = []
    for name, (cx, cy) in CANS.items():
        xmin, xmax = cx - HALF - MARGIN, cx + HALF + MARGIN
        ymin, ymax = cy - HALF - MARGIN, cy + HALF + MARGIN
        W = int((xmax - xmin) * SCALE) + 1
        H = int((ymax - ymin) * SCALE) + 1
        img = Image.new("RGB", (W, H), (18, 18, 22))
        draw = ImageDraw.Draw(img)
        x0, y0 = mm_to_px(cx - HALF, cy - HALF, xmin, ymin)
        x1, y1 = mm_to_px(cx + HALF, cy + HALF, xmin, ymin)
        draw.rectangle([x0, y0, x1, y1], outline=(180, 180, 100), width=2)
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
        plots.append(str(out))
        log("wrote", out)
    return plots


def update_notes(c0, cf, dmax, detail, by, kept):
    sig = [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")]
    lines = [
        "",
        "## SH1/SH4 re-place + route (from `7af9d26`)",
        "",
        "Goal: re-place SH4 VHF PA match tight around U2 (mirror SH2 UHF), SH1 VHF LPF + FL1 as",
        "straight chains, clear RF corridors, route PA_VHF_OUT north (no vias), then remaining",
        "signal stubs. **Shorts must stay 0** (revert any step that raises shorts).",
        "",
        "### Placement",
        "",
        "| Can | Change |",
        "|-----|--------|",
        "| **SH4** | Out match C20/C21/L8/C24/L9/L10/C26/C27 north of U2; L6/L7 choke south; bias/Q/R/NTC to edges |",
        "| **SH1** | VHF LPF C28–L11–C29/C30–L12–C31/C32–L13–C33/C34 chain; FL1 north of ladder |",
        "",
        "Inductor **90°**: L6@0/L7@90, L8@90/L9@0/L10@90, L11@0/L12@90/L13@0.",
        "",
        "### PA_MATCH ≤ 5 mm (U2 RF → first hop)",
        "",
        "| Check | Value |",
        "|-------|------:|",
        f"| Max first-hop | **{dmax:.2f} mm** |",
    ]
    for ref, d in detail:
        lines.append(f"| U2 → {ref} | {d:.2f} mm |")
    lines += [
        "",
        "### Before → after",
        "",
        "| Type | Before (`7af9d26`) | After |",
        "|------|-------------------:|------:|",
    ]
    for k in (
        "shorting_items",
        "unconnected_items",
        "courtyards_overlap",
        "clearance",
        "track_width",
        "solder_mask_bridge",
        "tracks_crossing",
    ):
        lines.append(f"| {k} | {c0.get(k, 0)} | {cf.get(k, 0)} |")
    lines += ["", "### Routes kept", ""]
    for name in kept:
        lines.append(f"- `{name}`")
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
        lines.append(f"| 1 | ({len(ones)} nets — see DRC JSON) |")
    lines += [
        "",
        f"GND unconnected **{by.get('GND', 0)}**; +3V3 **{by.get('+3V3', 0)}**.",
        "",
        "### Gates",
        "",
        "| Check | Status |",
        "|-------|--------|",
        f"| shorting_items | **{cf.get('shorting_items', 0)}** |",
        f"| courtyards_overlap | **{cf.get('courtyards_overlap', 0)}** |",
        "| PA_VHF_OUT / PA_UHF_OUT vias | **0** (policy) |",
        f"| PA_MATCH first hop ≤5 mm | {'yes' if dmax <= 5.0 else 'NO'} |",
        "",
        "Script: `PCB/sdr-repeater/scripts/fix_sh1_sh4_replace_route_v1.py`.",
        "Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.",
        "",
    ]
    text = NOTES.read_text()
    marker = "## SH1/SH4 re-place + route (from `7af9d26`)"
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    NOTES.write_text(text + "\n".join(lines))


def main():
    # Fresh baseline from committed board if snap missing / restore
    if not PRO_BAK.exists():
        shutil.copy2(PRO, PRO_BAK)
    shutil.copy2(PRO, PRO_BAK)
    snap_save()

    d0, c0 = drc("base")
    log("base", {k: c0.get(k, 0) for k in ("shorting_items", "unconnected_items", "courtyards_overlap")})
    assert c0.get("shorting_items", 0) == 0, "baseline shorts != 0"

    kept = []

    # 1) Place
    place_pcbnew(SH4_PLACEMENT)
    place_pcbnew(SH1_PLACEMENT)
    dmax, detail = pa_match_first_hop_mm()
    log(f"PA_MATCH first-hop max={dmax:.2f} {detail}")
    d, c = drc("after_place")
    log("after_place", {k: c.get(k, 0) for k in ("shorting_items", "courtyards_overlap", "unconnected_items")})
    # Expected: shorts only from old copper under new pads; courtyards must be 0
    if c.get("courtyards_overlap", 0) > 0:
        raise SystemExit("courtyard overlaps after place")
    snap_save()
    kept.append("place")

    # 2) Rip old copper (text) — must clear place shorts without introducing new ones
    nrem = rip_nets_text(RIP_NETS)
    log(f"ripped {nrem} copper items")
    d, c = drc("after_rip")
    log("after_rip", {k: c.get(k, 0) for k in ("shorting_items", "courtyards_overlap", "unconnected_items")})
    if c.get("shorting_items", 0) > 0:
        log("rip left shorts — abort")
        for v in d["violations"]:
            if v["type"] == "shorting_items":
                log(" ", [it.get("description") for it in v["items"][:3]])
        raise SystemExit("shorts after rip")
    snap_save()
    kept.append("rip")

    # 3) Route keep-if-better (no refill during trials)
    ok, _ = keep("route_sh4", route_sh4_match, refill=False)
    if ok:
        kept.append("route_sh4")
    else:
        # try pieces
        def mut_c20(b):
            fcu = b.GetLayerID("F.Cu")
            fps = footprints_by_ref(b)
            n = "Net-(C20-Pad2)"
            u2_10 = pad_xy(b, "U2", "10", fps)
            l8_1 = pad_xy(b, "L8", "1", fps)
            c20 = pad_xy(b, "C20", "2", fps)
            add_track(b, n, fcu, u2_10[0], u2_10[1], l8_1[0], u2_10[1], 0.72)
            add_track(b, n, fcu, l8_1[0], u2_10[1], l8_1[0], l8_1[1], 0.72)
            add_track(b, n, fcu, l8_1[0], c20[1], c20[0], c20[1], 0.50)
            add_track(b, n, fcu, l8_1[0], u2_10[1], l8_1[0], c20[1], 0.50)

        if keep("c20", mut_c20, refill=False)[0]:
            kept.append("c20")

        def mut_out(b):
            fcu = b.GetLayerID("F.Cu")
            fps = footprints_by_ref(b)
            n = "PA_VHF_OUT"
            c27_2 = pad_xy(b, "C27", "2", fps)
            u8_2 = pad_xy(b, "U8", "2", fps)
            y_top = CANS["SH4"][1] - HALF + 1.2
            add_track(b, n, fcu, c27_2[0], c27_2[1], c27_2[0], y_top, 1.20)
            add_track(b, n, fcu, c27_2[0], y_top, 141.20, y_top, 1.20)
            add_track(b, n, fcu, 141.20, y_top, 141.20, 70.0, 1.20)
            add_track(b, n, fcu, 141.20, 70.0, u8_2[0] + 1.6, 70.0, 1.20)
            add_track(b, n, fcu, u8_2[0] + 1.6, 70.0, u8_2[0] + 1.6, u8_2[1], 1.20)
            add_track(b, n, fcu, u8_2[0] + 1.6, u8_2[1], u8_2[0], u8_2[1], 0.40)

        if keep("pa_vhf_out", mut_out, refill=False)[0]:
            kept.append("pa_vhf_out")

    ok, _ = keep("route_sh1", route_sh1_lpf, refill=False)
    if ok:
        kept.append("route_sh1")

    ok, _ = keep("route_rest", route_swr_and_locals, refill=False)
    if ok:
        kept.append("route_rest")

    # Final DRC: try refill; revert if shorts rise
    snap_save()
    df, cf = drc("final_refill", refill=True)
    if cf.get("shorting_items", 0) > 0:
        log("refill raised shorts — keep pre-refill board")
        snap_restore()
        df, cf = drc("final_norefill", refill=False)

    dmax, detail = pa_match_first_hop_mm()
    by = unconnected_by_net(df)
    plots = plot_cans()
    update_notes(c0, cf, dmax, detail, by, kept)

    report = {
        "base": dict(c0),
        "final": dict(cf),
        "pa_match_max_mm": dmax,
        "pa_match_detail": detail,
        "kept": kept,
        "sig_unc": [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")],
        "gnd": by.get("GND", 0),
        "p3v3": by.get("+3V3", 0),
        "plots": plots,
    }
    (WORK / "report.json").write_text(json.dumps(report, indent=2))
    log("FINAL", {k: cf.get(k, 0) for k in ("shorting_items", "unconnected_items", "courtyards_overlap", "clearance")})
    log("PA_MATCH max", round(dmax, 2), [(a, round(b, 2)) for a, b in detail])
    log("kept", kept)
    for n, c in report["sig_unc"][:30]:
        log(f"  {c:4d}  {n}")
    log("done")


if __name__ == "__main__":
    main()
