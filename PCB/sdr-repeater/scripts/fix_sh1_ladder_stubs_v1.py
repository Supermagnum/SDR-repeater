#!/usr/bin/env python3
"""layout-v1 follow-up: SH1 LPF ladder + high-count stubs. Shorts must stay 0."""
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
WORK = Path("/tmp/sdr-sh1-ladder-v1")
WORK.mkdir(parents=True, exist_ok=True)
PRO_BAK = WORK / "pro.bak"
SNAP = WORK / "snap.kicad_pcb"
IMG = REPO / "docs" / "img" / "layout"
NOTES = REPO / "docs" / "layout-notes.md"
CANS = {"SH1": (141.07, 51.92), "SH2": (94.32, 51.92), "SH3": (95.07, 104.68), "SH4": (141.20, 104.68)}
HALF = 22.185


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


def fps_map(b):
    return {fp.GetReference(): fp for fp in b.GetFootprints()}


def pad_xy(b, ref, num, fps=None):
    if fps is None:
        fps = fps_map(b)
    fp = fps[ref]
    for p in fp.Pads():
        if p.GetNumber() == str(num):
            return to_mm(p.GetPosition().x), to_mm(p.GetPosition().y)
    raise KeyError(f"{ref}.{num}")


def keep(tag, mut, refill=True):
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
    log(f"  KEEP {tag} unc={c['unconnected_items']} clr={c.get('clearance',0)}")
    snap_save()
    return True, c


def text_drop_gnd_vias(pred) -> int:
    text = PCB.read_text()
    out = []
    pos = 0
    rem = 0
    rx = re.compile(r"\n(\t+)\((segment|via|arc)[\s\n]")
    while True:
        m = rx.search(text, pos)
        if not m:
            out.append(text[pos:])
            break
        start = m.start() + 1
        k = start
        depth = 0
        while k < len(text):
            if text[k] == "(":
                depth += 1
            elif text[k] == ")":
                depth -= 1
                if depth == 0:
                    end = k + 1
                    break
            k += 1
        chunk = text[start:end]
        drop = False
        if "(net \"GND\")" in chunk and chunk.lstrip().startswith("(via"):
            am = re.search(r"\(at ([-\d.]+) ([-\d.]+)\)", chunk)
            if am and pred(float(am.group(1)), float(am.group(2))):
                drop = True
        if drop:
            out.append(text[pos : m.start()])
            rem += 1
        else:
            out.append(text[pos:end])
        pos = end
    PCB.write_text("".join(out))
    return rem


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
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Rectangle

    text = PCB.read_text()
    segs = [
        tuple(map(float, m.groups()[:5])) + (m.group(6),)
        for m in re.finditer(
            r'\(segment\n\t\t\(start ([-\d.]+) ([-\d.]+)\)\n\t\t\(end ([-\d.]+) ([-\d.]+)\)\n\t\t\(width ([-\d.]+)\)\n\t\t\(layer "F.Cu"\)\n\t\t\(net "([^"]*)"\)',
            text,
        )
    ]
    vias = [
        (float(m.group(1)), float(m.group(2)), float(m.group(3)), m.group(4))
        for m in re.finditer(
            r'\(via\n\t\t\(at ([-\d.]+) ([-\d.]+)\)\n\t\t\(size ([-\d.]+)\)\n\t\t\(drill [-\d.]+\)\n\t\t\(layers "F.Cu" "B.Cu"\)\n\t\t\(net "([^"]*)"\)',
            text,
        )
    ]

    def net_color(net):
        if not net or net == "GND":
            return (0.25, 0.25, 0.25)
        if net.startswith("+"):
            return (0.85, 0.25, 0.25)
        if "Pad2" in net and any(f"Net-(C{n}-" in net for n in (1, 3, 6, 10, 15, 17, 20, 24, 26, 29, 31)):
            return (0.95, 0.65, 0.15)
        if any(k in net for k in ("RF", "VHF", "UHF", "PA_", "antenna", "Att", "RFC")):
            return (0.15, 0.75, 0.30)
        return (0.30, 0.55, 0.85)

    plots = []
    for name, (cx, cy) in CANS.items():
        fig, ax = plt.subplots(figsize=(8, 8), dpi=110)
        ax.set_facecolor("#121216")
        fig.patch.set_facecolor("#121216")
        ax.add_patch(Rectangle((cx - HALF, cy - HALF), 2 * HALF, 2 * HALF, fill=False, edgecolor="#b4b464", lw=1.5))
        xmin, xmax = cx - HALF - 3, cx + HALF + 3
        ymin, ymax = cy - HALF - 3, cy + HALF + 3
        for x0, y0, x1, y1, w, net in segs:
            if (xmin - 2 <= x0 <= xmax + 2 or xmin - 2 <= x1 <= xmax + 2) and (
                ymin - 2 <= y0 <= ymax + 2 or ymin - 2 <= y1 <= ymax + 2
            ):
                ax.plot([x0, x1], [y0, y1], color=net_color(net), lw=max(0.4, w * 2.2), solid_capstyle="round")
        for x, y, sz, net in vias:
            if xmin <= x <= xmax and ymin <= y <= ymax:
                ax.add_patch(Circle((x, y), sz / 2, fill=False, edgecolor="#ccc", lw=0.5))
        ax.set_xlim(xmin, xmax)
        ax.set_ylim(ymax, ymin)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_title(f"{name} F.Cu  center=({cx:.1f},{cy:.1f})", color="white", fontsize=10, loc="left")
        out = IMG / f"can_{name}_FCu.png"
        fig.savefig(out, bbox_inches="tight", facecolor=fig.get_facecolor())
        plt.close(fig)
        plots.append(str(out))
        log("wrote", out)
    return plots


def update_notes(c0, cf, kept, by):
    sig = [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")]
    lines = [
        "",
        "## SH1 ladder + stubs (from `f2ef1dd`)",
        "",
        "Finish SH1 VHF LPF / FL1 copper and high-count signal stubs after SH1/SH4 re-place.",
        "**Shorts must stay 0** (keep-if-better; text-drop blocking GND vias in LPF corridor).",
        "",
        "### Before → after",
        "",
        "| Type | Before (`f2ef1dd`) | After |",
        "|------|-------------------:|------:|",
    ]
    for k in (
        "shorting_items",
        "unconnected_items",
        "courtyards_overlap",
        "clearance",
        "track_width",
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
        lines.append(f"| 1 | ({len(ones)} nets) |")
    lines += [
        "",
        f"GND **{by.get('GND', 0)}**; +3V3 **{by.get('+3V3', 0)}**.",
        "",
        "Script: `PCB/sdr-repeater/scripts/fix_sh1_ladder_stubs_v1.py`.",
        "Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.",
        "",
    ]
    text = NOTES.read_text()
    marker = "## SH1 ladder + stubs (from `f2ef1dd`)"
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    NOTES.write_text(text + "\n".join(lines))


def main():
    shutil.copy2(PRO, PRO_BAK)
    snap_save()
    d0, c0 = drc("base")
    log("base", {k: c0.get(k, 0) for k in ("shorting_items", "unconnected_items", "courtyards_overlap")})
    assert c0.get("shorting_items", 0) == 0
    kept = []

    # Drop GND vias sitting on the LPF signal row / approach
    def pred(x, y):
        return (133.5 <= x <= 151.5 and 49.0 <= y <= 51.0) or (138.0 <= x <= 146.0 and 55.5 <= y <= 57.2)

    rem = text_drop_gnd_vias(pred)
    log(f"dropped {rem} GND vias in LPF corridor")
    d, c = drc("via_drop", refill=True)
    if c.get("shorting_items", 0) > 0:
        log("via drop raised shorts — restore")
        snap_restore()
    else:
        log(f"  KEEP via_drop unc={c['unconnected_items']}")
        snap_save()
        kept.append(f"gnd_via_drop({rem})")

    # --- VHF: west of U7 then north to L11 row ---
    def mut_vhf(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "VHF"
        u7 = pad_xy(b, "U7", "2", fps)
        l11 = pad_xy(b, "L11", "1", fps)
        c28 = pad_xy(b, "C28", "1", fps)
        c29 = pad_xy(b, "C29", "1", fps)
        # west clearance off U7 EP, up to L11 y, east into L11
        add_track(b, n, fcu, u7[0], u7[1], 124.20, u7[1], 0.40)
        add_track(b, n, fcu, 124.20, u7[1], 124.20, l11[1], 1.20)
        add_track(b, n, fcu, 124.20, l11[1], l11[0], l11[1], 1.20)
        # C29 || L11 — stub south to C29.1
        add_track(b, n, fcu, l11[0], l11[1], c29[0], l11[1], 0.40)
        add_track(b, n, fcu, c29[0], l11[1], c29[0], c29[1], 0.40)
        # C28 shunt north of chain
        add_track(b, n, fcu, c28[0], l11[1], c28[0], c28[1], 0.40)
        add_track(b, n, fcu, 124.20, l11[1], c28[0], l11[1], 1.20)

    ok, _ = keep("vhf", mut_vhf, refill=True)
    if ok:
        kept.append("VHF")

    # --- Net-(C29-Pad2) mid1 ---
    def mut_c29(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(C29-Pad2)"
        l11 = pad_xy(b, "L11", "2", fps)
        c29 = pad_xy(b, "C29", "2", fps)
        c30 = pad_xy(b, "C30", "2", fps)
        c31 = pad_xy(b, "C31", "1", fps)
        l12 = pad_xy(b, "L12", "1", fps)
        # spine along L11.2 y east, then to L12.1
        add_track(b, n, fcu, l11[0], l11[1], c29[0], l11[1], 0.40)
        add_track(b, n, fcu, c29[0], l11[1], c29[0], c29[1], 0.40)
        add_track(b, n, fcu, l11[0], l11[1], l11[0], l12[1], 1.20)
        add_track(b, n, fcu, l11[0], l12[1], l12[0], l12[1], 1.20)
        # C30 signal stub only (pad2 north)
        add_track(b, n, fcu, c30[0], c30[1], c30[0], l11[1], 0.35)
        add_track(b, n, fcu, c30[0], l11[1], l11[0], l11[1], 0.40)
        # C31.1
        add_track(b, n, fcu, c31[0], c31[1], c31[0], l11[1], 0.35)
        add_track(b, n, fcu, c31[0], l11[1], l11[0], l11[1], 0.40)

    ok, _ = keep("c29", mut_c29, refill=True)
    if ok:
        kept.append("Net-(C29-Pad2)")
    else:
        # smaller: L11-C29-L12 only
        def mut_c29s(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "Net-(C29-Pad2)"
            l11 = pad_xy(b, "L11", "2", fps)
            c29 = pad_xy(b, "C29", "2", fps)
            l12 = pad_xy(b, "L12", "1", fps)
            add_track(b, n, fcu, l11[0], l11[1], c29[0], l11[1], 0.40)
            add_track(b, n, fcu, c29[0], l11[1], c29[0], c29[1], 0.40)
            add_track(b, n, fcu, l11[0], l11[1], l11[0], l12[1], 1.20)
            add_track(b, n, fcu, l11[0], l12[1], l12[0], l12[1], 1.20)

        if keep("c29s", mut_c29s, refill=True)[0]:
            kept.append("Net-(C29-Pad2)_core")

            def mut_c30(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "Net-(C29-Pad2)"
                c30 = pad_xy(b, "C30", "2", fps)
                l11 = pad_xy(b, "L11", "2", fps)
                add_track(b, n, fcu, c30[0], c30[1], c30[0], l11[1], 0.30)
                add_track(b, n, fcu, c30[0], l11[1], l11[0], l11[1], 0.30)

            if keep("c30", mut_c30, refill=True)[0]:
                kept.append("C30")

            def mut_c31a(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "Net-(C29-Pad2)"
                c31 = pad_xy(b, "C31", "1", fps)
                l12 = pad_xy(b, "L12", "1", fps)
                add_track(b, n, fcu, c31[0], c31[1], c31[0], l12[1], 0.30)
                add_track(b, n, fcu, c31[0], l12[1], l12[0], l12[1], 0.30)

            if keep("c31a", mut_c31a, refill=True)[0]:
                kept.append("C31.1")

    # --- Net-(C31-Pad2) mid2 ---
    def mut_c31(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(C31-Pad2)"
        l12 = pad_xy(b, "L12", "2", fps)
        l13 = pad_xy(b, "L13", "1", fps)
        c31 = pad_xy(b, "C31", "2", fps)
        c32 = pad_xy(b, "C32", "2", fps)
        c33 = pad_xy(b, "C33", "1", fps)
        add_track(b, n, fcu, l12[0], l12[1], l12[0], l13[1], 1.20)
        add_track(b, n, fcu, l12[0], l13[1], l13[0], l13[1], 1.20)
        add_track(b, n, fcu, c31[0], c31[1], c31[0], l13[1], 0.30)
        add_track(b, n, fcu, c31[0], l13[1], l13[0], l13[1], 0.30)
        add_track(b, n, fcu, c32[0], c32[1], c32[0], l13[1], 0.30)
        add_track(b, n, fcu, c32[0], l13[1], l13[0], l13[1], 0.30)
        add_track(b, n, fcu, c33[0], c33[1], c33[0], l13[1], 0.30)
        add_track(b, n, fcu, c33[0], l13[1], l13[0], l13[1], 0.30)

    ok, _ = keep("c31", mut_c31, refill=True)
    if ok:
        kept.append("Net-(C31-Pad2)")
    else:

        def mut_c31s(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "Net-(C31-Pad2)"
            l12 = pad_xy(b, "L12", "2", fps)
            l13 = pad_xy(b, "L13", "1", fps)
            c31 = pad_xy(b, "C31", "2", fps)
            add_track(b, n, fcu, l12[0], l12[1], l12[0], l13[1], 1.20)
            add_track(b, n, fcu, l12[0], l13[1], l13[0], l13[1], 1.20)
            add_track(b, n, fcu, c31[0], c31[1], c31[0], l13[1], 0.30)
            add_track(b, n, fcu, c31[0], l13[1], l13[0], l13[1], 0.30)

        if keep("c31s", mut_c31s, refill=True)[0]:
            kept.append("Net-(C31-Pad2)_core")

            def mut_c32(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "Net-(C31-Pad2)"
                c32 = pad_xy(b, "C32", "2", fps)
                l13 = pad_xy(b, "L13", "1", fps)
                add_track(b, n, fcu, c32[0], c32[1], c32[0], l13[1], 0.30)
                add_track(b, n, fcu, c32[0], l13[1], l13[0], l13[1], 0.30)

            if keep("c32", mut_c32, refill=True)[0]:
                kept.append("C32")

            def mut_c33(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "Net-(C31-Pad2)"
                c33 = pad_xy(b, "C33", "1", fps)
                l13 = pad_xy(b, "L13", "1", fps)
                add_track(b, n, fcu, l13[0], l13[1], c33[0], l13[1], 0.30)
                add_track(b, n, fcu, c33[0], l13[1], c33[0], c33[1], 0.30)

            if keep("c33", mut_c33, refill=True)[0]:
                kept.append("C33.1")

    # --- VHF/UHF-OUT ---
    def mut_vout(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "VHF{slash}UHF-OUT"
        l13 = pad_xy(b, "L13", "2", fps)
        c33 = pad_xy(b, "C33", "2", fps)
        c34 = pad_xy(b, "C34", "2", fps)
        fl = pad_xy(b, "FL1", "3", fps)
        u3 = pad_xy(b, "U3", "1", fps)
        add_track(b, n, fcu, l13[0], l13[1], c33[0], l13[1], 0.35)
        add_track(b, n, fcu, c33[0], l13[1], c33[0], c33[1], 0.35)
        add_track(b, n, fcu, l13[0], l13[1], c34[0], l13[1], 1.20)
        add_track(b, n, fcu, c34[0], l13[1], c34[0], c34[1], 0.35)
        # east then south to U3
        add_track(b, n, fcu, c34[0], l13[1], c34[0], u3[1], 1.20)
        add_track(b, n, fcu, c34[0], u3[1], u3[0], u3[1], 1.20)
        # FL1.3 south to L13 row
        add_track(b, n, fcu, fl[0], fl[1], fl[0], l13[1], 1.20)
        add_track(b, n, fcu, fl[0], l13[1], l13[0], l13[1], 1.20)

    ok, _ = keep("vout", mut_vout, refill=True)
    if ok:
        kept.append("VHF/UHF-OUT")
    else:

        def mut_vout_core(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "VHF{slash}UHF-OUT"
            l13 = pad_xy(b, "L13", "2", fps)
            u3 = pad_xy(b, "U3", "1", fps)
            add_track(b, n, fcu, l13[0], l13[1], 150.50, l13[1], 1.20)
            add_track(b, n, fcu, 150.50, l13[1], 150.50, u3[1], 1.20)
            add_track(b, n, fcu, 150.50, u3[1], u3[0], u3[1], 1.20)

        if keep("vout_core", mut_vout_core, refill=True)[0]:
            kept.append("VHF/UHF-OUT_core")

            def mut_fl(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "VHF{slash}UHF-OUT"
                fl = pad_xy(b, "FL1", "3", fps)
                l13 = pad_xy(b, "L13", "2", fps)
                add_track(b, n, fcu, fl[0], fl[1], fl[0], l13[1], 1.20)
                add_track(b, n, fcu, fl[0], l13[1], l13[0], l13[1], 1.20)

            if keep("fl1_3", mut_fl, refill=True)[0]:
                kept.append("FL1.3")

            def mut_c34(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "VHF{slash}UHF-OUT"
                c34 = pad_xy(b, "C34", "2", fps)
                add_track(b, n, fcu, c34[0], c34[1], c34[0], 53.50, 0.35)
                add_track(b, n, fcu, c34[0], 53.50, 148.287, 53.50, 0.35)

            if keep("c34", mut_c34, refill=True)[0]:
                kept.append("C34")

            def mut_c33o(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "VHF{slash}UHF-OUT"
                c33 = pad_xy(b, "C33", "2", fps)
                l13 = pad_xy(b, "L13", "2", fps)
                add_track(b, n, fcu, l13[0], l13[1], c33[0], l13[1], 0.35)
                add_track(b, n, fcu, c33[0], l13[1], c33[0], c33[1], 0.35)

            if keep("c33o", mut_c33o, refill=True)[0]:
                kept.append("C33.2")

    # --- UHF to FL1 ---
    def mut_uhf(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "UHF"
        u7 = pad_xy(b, "U7", "23", fps)
        fl = pad_xy(b, "FL1", "1", fps)
        # east of U7 then north (avoid EP / +3V3 on north pads)
        add_track(b, n, fcu, u7[0], u7[1], 131.50, u7[1], 0.40)
        add_track(b, n, fcu, 131.50, u7[1], 131.50, fl[1], 1.20)
        add_track(b, n, fcu, 131.50, fl[1], fl[0], fl[1], 1.20)

    ok, _ = keep("uhf", mut_uhf, refill=True)
    if ok:
        kept.append("UHF")
    else:

        def mut_uhf2(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "UHF"
            u7 = pad_xy(b, "U7", "23", fps)
            fl = pad_xy(b, "FL1", "1", fps)
            add_track(b, n, fcu, u7[0], u7[1], u7[0], 61.5, 0.40)
            add_track(b, n, fcu, u7[0], 61.5, 132.0, 61.5, 1.20)
            add_track(b, n, fcu, 132.0, 61.5, 132.0, fl[1], 1.20)
            add_track(b, n, fcu, 132.0, fl[1], fl[0], fl[1], 1.20)

        if keep("uhf2", mut_uhf2, refill=True)[0]:
            kept.append("UHF")

    # --- D1-K / D2-K ---
    def mut_d1(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(D1-K)"
        d1 = pad_xy(b, "D1", "1", fps)
        fb1 = pad_xy(b, "FB1", "1", fps)
        r22 = pad_xy(b, "R22", "2", fps)
        c42 = pad_xy(b, "C42", "2", fps)
        # D1-FB1 only first (same y) — avoid FB1.2 net
        add_track(b, n, fcu, d1[0], d1[1], fb1[0], fb1[1], 0.25)

    ok, _ = keep("d1a", mut_d1, refill=True)
    if ok:
        kept.append("D1-FB1")

        def mut_d1b(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "Net-(D1-K)"
            fb1 = pad_xy(b, "FB1", "1", fps)
            r22 = pad_xy(b, "R22", "2", fps)
            add_track(b, n, fcu, fb1[0], fb1[1], r22[0], fb1[1], 0.25)
            add_track(b, n, fcu, r22[0], fb1[1], r22[0], r22[1], 0.25)

        if keep("d1b", mut_d1b, refill=True)[0]:
            kept.append("D1-R22")

            def mut_d1c(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "Net-(D1-K)"
                r22 = pad_xy(b, "R22", "2", fps)
                c42 = pad_xy(b, "C42", "2", fps)
                add_track(b, n, fcu, r22[0], r22[1], c42[0], r22[1], 0.25)
                add_track(b, n, fcu, c42[0], r22[1], c42[0], c42[1], 0.25)

            if keep("d1c", mut_d1c, refill=True)[0]:
                kept.append("D1-C42")

    def mut_d2(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(D2-K)"
        # may already have D2-FB2; extend to R23/C43
        fb2 = pad_xy(b, "FB2", "1", fps)
        r23 = pad_xy(b, "R23", "2", fps)
        c43 = pad_xy(b, "C43", "2", fps)
        add_track(b, n, fcu, fb2[0], fb2[1], r23[0], fb2[1], 0.25)
        add_track(b, n, fcu, r23[0], fb2[1], r23[0], r23[1], 0.25)
        add_track(b, n, fcu, r23[0], r23[1], c43[0], r23[1], 0.25)
        add_track(b, n, fcu, c43[0], r23[1], c43[0], c43[1], 0.25)

    if keep("d2", mut_d2, refill=True)[0]:
        kept.append("D2-R23-C43")
    else:

        def mut_d2a(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "Net-(D2-K)"
            fb2 = pad_xy(b, "FB2", "1", fps)
            r23 = pad_xy(b, "R23", "2", fps)
            add_track(b, n, fcu, fb2[0], fb2[1], r23[0], fb2[1], 0.25)
            add_track(b, n, fcu, r23[0], fb2[1], r23[0], r23[1], 0.25)

        if keep("d2a", mut_d2a, refill=True)[0]:
            kept.append("D2-R23")

    # --- U10/U11 C1 island ties (south row only — avoid pad18 GND) ---
    def mut_u10(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(U10-C1)"
        # south C1 pads 16/17/19/20 at y~94.74
        pads = [pad_xy(b, "U10", p, fps) for p in ("16", "17", "19", "20")]
        y = pads[0][1]
        for i in range(len(pads) - 1):
            add_track(b, n, fcu, pads[i][0], y, pads[i + 1][0], y, 0.18)
        # east pad15 down to row
        p15 = pad_xy(b, "U10", "15", fps)
        add_track(b, n, fcu, p15[0], p15[1], p15[0], y, 0.18)
        add_track(b, n, fcu, p15[0], y, pads[-1][0] if pads[-1][0] < p15[0] else pads[0][0], y, 0.18)

    if keep("u10", mut_u10, refill=True)[0]:
        kept.append("Net-(U10-C1)_island")

        def mut_u10r(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "Net-(U10-C1)"
            p16 = pad_xy(b, "U10", "16", fps)
            r26 = pad_xy(b, "R26", "2", fps)
            add_track(b, n, fcu, p16[0], p16[1], p16[0], 93.5, 0.18)
            add_track(b, n, fcu, p16[0], 93.5, r26[0], 93.5, 0.18)
            add_track(b, n, fcu, r26[0], 93.5, r26[0], r26[1], 0.18)

        if keep("u10r", mut_u10r, refill=True)[0]:
            kept.append("U10-R26")

    def mut_u11(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(U11-C1)"
        pads = [pad_xy(b, "U11", p, fps) for p in ("16", "17", "19", "20")]
        y = pads[0][1]
        for i in range(len(pads) - 1):
            add_track(b, n, fcu, pads[i][0], y, pads[i + 1][0], y, 0.18)
        p15 = pad_xy(b, "U11", "15", fps)
        add_track(b, n, fcu, p15[0], p15[1], p15[0], y, 0.18)
        add_track(b, n, fcu, p15[0], y, pads[0][0], y, 0.18)

    if keep("u11", mut_u11, refill=True)[0]:
        kept.append("Net-(U11-C1)_island")

        def mut_u11r(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "Net-(U11-C1)"
            p16 = pad_xy(b, "U11", "16", fps)
            r29 = pad_xy(b, "R29", "2", fps)
            add_track(b, n, fcu, p16[0], p16[1], p16[0], 93.5, 0.18)
            add_track(b, n, fcu, p16[0], 93.5, r29[0], 93.5, 0.18)
            add_track(b, n, fcu, r29[0], 93.5, r29[0], r29[1], 0.18)

        if keep("u11r", mut_u11r, refill=True)[0]:
            kept.append("U11-R29")

    df, cf = drc("final", refill=True)
    if cf.get("shorting_items", 0) > 0:
        snap_restore()
        df, cf = drc("final2", refill=True)

    by = unconnected_by_net(df)
    plots = plot_cans()
    update_notes(c0, cf, kept, by)
    report = {
        "base": dict(c0),
        "final": dict(cf),
        "kept": kept,
        "sig": [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")],
        "gnd": by.get("GND", 0),
        "p3v3": by.get("+3V3", 0),
        "plots": plots,
    }
    (WORK / "report.json").write_text(json.dumps(report, indent=2))
    log("FINAL", {k: cf.get(k, 0) for k in ("shorting_items", "unconnected_items", "courtyards_overlap", "clearance")})
    log("kept", kept)
    for n, c in report["sig"][:25]:
        log(f"  {c:4d}  {n}")
    log("done")


if __name__ == "__main__":
    main()
