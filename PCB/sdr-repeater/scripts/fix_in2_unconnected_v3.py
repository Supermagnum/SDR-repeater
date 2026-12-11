#!/usr/bin/env python3
"""layout-v1 pass3: SPI_MISO vias, filter/SH4 hops, fences. Refill via kicad-cli."""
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
WORK = Path("/tmp/sdr-in2-unc3b")
WORK.mkdir(parents=True, exist_ok=True)
PRO_BAK = WORK / "pro.bak"
SNAP = WORK / "snap.kicad_pcb"
IMG = REPO / "docs" / "img" / "layout"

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
    v.SetWidth(mm(0.45))
    v.SetDrill(mm(0.20))
    b.Add(v)


def in_can(x, y):
    for n, (cx, cy) in CANS.items():
        if abs(x - cx) <= HALF and abs(y - cy) <= HALF:
            return n
    return None


def keep(tag, mut):
    snap_save()
    b = LoadBoard()
    mut(b)
    save(b)
    # refill via CLI (safer than ZONE_FILLER in-process)
    d, c = drc(tag, refill=True)
    if c.get("shorting_items", 0) > 0:
        log(f"  REVERT {tag} shorts={c['shorting_items']}")
        for v in d["violations"]:
            if v["type"] == "shorting_items":
                log("   ", [it.get("description") for it in v["items"]])
        snap_restore()
        return False, c
    log(f"  KEEP {tag} unc={c['unconnected_items']} clr={c.get('clearance',0)}")
    snap_save()
    return True, c


def main():
    shutil.copy2(PRO, PRO_BAK)
    snap_save()
    d0, c0 = drc("base")
    log("base", c0.get("shorting_items"), c0.get("unconnected_items"))
    assert c0.get("shorting_items", 0) == 0

    # clean dangling C29
    def mut_clean(b):
        doomed = [t for t in b.GetTracks() if t.GetNetname() == "Net-(C29-Pad2)"]
        for t in doomed:
            b.Remove(t)
        log(f"  removed {len(doomed)} C29")

    keep("clean_c29", mut_clean)

    # SPI_MISO layer-transition vias (not near RF_IN @ x=122.62)
    def mut_spi(b):
        # join In2 (150.35,69.92)-(128.50,69.80) to In3 at 128.50
        # join In3 end (111,76.80) to In2 continuation — use 110.5,77.3 on both if needed
        for xy in ((128.50, 69.80), (111.00, 76.80)):
            add_via(b, "SPI_MISO", *xy)
            log("  SPI via", xy)

    keep("spi_vias", mut_spi)

    # C29 full
    def mut_c29(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        n = "Net-(C29-Pad2)"
        add_track(b, n, fcu, 121.213, 58.000, 121.213, 57.800, 0.25)
        add_via(b, n, 121.213, 57.800)
        add_track(b, n, in3, 121.213, 57.800, 135.500, 57.800, 0.25)
        add_track(b, n, in3, 135.500, 57.800, 135.500, 58.500, 0.25)
        add_track(b, n, in3, 135.500, 58.500, 141.500, 58.500, 0.25)
        add_via(b, n, 141.500, 58.500)
        add_track(b, n, fcu, 141.500, 58.500, 141.500, 55.000, 0.25)
        add_track(b, n, fcu, 141.500, 55.000, 142.725, 55.000, 0.25)
        add_track(b, n, fcu, 141.500, 55.800, 146.000, 55.800, 0.25)
        add_track(b, n, fcu, 146.000, 55.800, 146.000, 55.788, 0.25)
        add_via(b, n, 124.500, 57.800)
        add_track(b, n, in3, 121.213, 57.800, 124.500, 57.800, 0.25)
        add_track(b, n, fcu, 124.500, 57.800, 124.500, 52.775, 0.25)

    keep("c29", mut_c29)

    def mut_c31(b):
        fcu = b.GetLayerID("F.Cu")
        n = "Net-(C31-Pad2)"
        add_track(b, n, fcu, 146.000, 54.212, 146.000, 54.500, 0.25)
        add_track(b, n, fcu, 146.000, 54.500, 144.275, 54.500, 0.25)
        add_track(b, n, fcu, 144.275, 54.500, 144.275, 55.000, 0.25)
        add_track(b, n, fcu, 146.000, 54.500, 149.275, 54.500, 0.25)
        add_track(b, n, fcu, 149.275, 54.500, 149.275, 52.500, 0.25)
        add_track(b, n, fcu, 149.275, 54.500, 150.213, 54.500, 0.25)
        add_track(b, n, fcu, 150.213, 54.500, 150.213, 56.000, 0.25)
        add_track(b, n, fcu, 149.275, 54.500, 149.275, 56.000, 0.25)
        add_track(b, n, fcu, 149.275, 56.000, 149.000, 56.000, 0.25)
        add_track(b, n, fcu, 149.000, 56.000, 149.000, 59.425, 0.25)

    keep("c31", mut_c31)

    def mut_vout(b):
        fcu = b.GetLayerID("F.Cu")
        n = "VHF{slash}UHF-OUT"
        add_track(b, n, fcu, 151.787, 56.000, 153.400, 56.000, 0.30)
        add_track(b, n, fcu, 153.400, 56.000, 153.400, 59.325, 0.30)
        add_track(b, n, fcu, 153.400, 59.325, 152.500, 59.325, 0.30)
        add_track(b, n, fcu, 153.400, 59.325, 153.400, 62.340, 1.20)
        add_track(b, n, fcu, 153.400, 62.340, 152.460, 62.340, 1.20)

    keep("vout", mut_vout)

    def mut_c20(b):
        fcu = b.GetLayerID("F.Cu")
        n = "Net-(C20-Pad2)"
        add_track(b, n, fcu, 146.150, 106.680, 146.150, 107.800, 0.30)
        add_track(b, n, fcu, 146.150, 107.800, 150.150, 107.800, 0.72)
        add_track(b, n, fcu, 150.150, 107.800, 150.150, 106.680, 0.30)
        add_track(b, n, fcu, 150.150, 107.800, 152.500, 107.800, 0.72)
        add_track(b, n, fcu, 152.500, 107.800, 152.500, 94.100, 0.72)
        add_track(b, n, fcu, 152.500, 94.100, 150.700, 94.100, 0.30)
        add_track(b, n, fcu, 138.662, 105.500, 128.200, 105.500, 0.72)
        add_track(b, n, fcu, 128.200, 105.500, 128.200, 107.165, 0.30)

    keep("c20", mut_c20)

    def mut_c24(b):
        fcu = b.GetLayerID("F.Cu")
        n = "Net-(C24-Pad2)"
        add_track(b, n, fcu, 134.015, 91.500, 142.000, 91.500, 0.50)
        add_track(b, n, fcu, 142.000, 91.500, 142.000, 91.787, 0.30)
        add_track(b, n, fcu, 142.000, 91.500, 152.000, 91.500, 0.50)
        add_track(b, n, fcu, 152.000, 91.500, 152.000, 113.680, 0.50)
        add_track(b, n, fcu, 152.000, 113.680, 144.150, 113.680, 0.30)

    keep("c24", mut_c24)

    def mut_local(b):
        fcu = b.GetLayerID("F.Cu")
        add_track(b, "Net-(U10-C1)", fcu, 87.0, 94.7425, 87.5, 94.7425, 0.18)
        add_track(b, "Net-(U10-PUP_{1})", fcu, 87.5, 98.6175, 88.0, 98.6175, 0.18)
        add_track(b, "Net-(U11-PUP_{1})", fcu, 94.5, 98.6175, 95.0, 98.6175, 0.18)

    keep("local", mut_local)

    # fences one-by-one
    b = LoadBoard()
    fcu = b.GetLayerID("F.Cu")
    trunks = []
    for t in b.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T or t.GetLayer() != fcu:
            continue
        if abs(to_mm(t.GetWidth()) - 1.20) > 0.05:
            continue
        net = t.GetNetname()
        if not any(k in net for k in ("RF", "VHF", "UHF", "PA_", "antenna")):
            continue
        a, e = t.GetStart(), t.GetEnd()
        x0, y0, x1, y1 = to_mm(a.x), to_mm(a.y), to_mm(e.x), to_mm(e.y)
        if in_can((x0 + x1) / 2, (y0 + y1) / 2) != "SH1":
            continue
        trunks.append((x0, y0, x1, y1))
    gnd = [
        (to_mm(t.GetPosition().x), to_mm(t.GetPosition().y))
        for t in b.GetTracks()
        if t.Type() == pcbnew.PCB_VIA_T and t.GetNetname() == "GND"
    ]
    cands = []
    for x0, y0, x1, y1 in trunks:
        L = hypot(x0, y0, x1, y1)
        if L < 3:
            continue
        dx, dy = (x1 - x0) / L, (y1 - y0) / L
        px, py = -dy, dx
        n = max(1, int(L / 2.8))
        for i in range(n + 1):
            t = i / n
            cx, cy = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            for s in (-1.0, 1.0):
                fx, fy = cx + s * 1.75 * px, cy + s * 1.75 * py
                if in_can(fx, fy) != "SH1":
                    continue
                if any(hypot(fx, fy, gx, gy) < 2.8 for gx, gy in gnd + cands):
                    continue
                bad = False
                for a0, b0, a1, b1 in trunks:
                    dx_, dy_ = a1 - a0, b1 - b0
                    L2 = dx_ * dx_ + dy_ * dy_
                    if L2 < 1e-12:
                        dd = hypot(fx, fy, a0, b0)
                    else:
                        tt = max(0, min(1, ((fx - a0) * dx_ + (fy - b0) * dy_) / L2))
                        dd = hypot(fx, fy, a0 + tt * dx_, b0 + tt * dy_)
                    if dd < 0.6 + 0.225 + 0.65:
                        bad = True
                        break
                if bad:
                    continue
                cands.append((fx, fy))
    log("fence cands", len(cands))
    fk = 0
    for i, (fx, fy) in enumerate(cands[:25]):

        def mut(b, x=fx, y=fy):
            add_via(b, "GND", x, y)

        ok, _ = keep(f"f{i}", mut)
        if ok:
            fk += 1
            gnd.append((fx, fy))
    log("fences kept", fk)

    df, cf = drc("final", refill=True)
    if cf.get("shorting_items", 0) > 0:
        log("FINAL SHORTS restore")
        snap_restore()
        df, cf = drc("final2", refill=True)

    by = Counter()
    for u in df["unconnected_items"]:
        nets = set()
        for it in u.get("items") or []:
            m = re.search(r"\[([^\]]+)\]", it.get("description", ""))
            if m:
                nets.add(m.group(1))
        for n in nets or ["UNKNOWN"]:
            by[n] += 1
    sig = [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")]
    log("FINAL", {k: cf.get(k, 0) for k in ("shorting_items", "unconnected_items", "clearance", "track_width")})
    for n, c in sig:
        log(f"  {c:4d}  {n}")
    log(f"GND={by.get('GND',0)} +3V3={by.get('+3V3',0)}")

    # plots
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
        if "Pad2" in net and any(f"Net-(C{n}-" in net for n in (1, 3, 6, 10, 15, 17, 20, 24, 26, 29, 31)):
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
                (to_mm(p.GetPosition().x), to_mm(p.GetPosition().y), to_mm(p.GetSize().x), to_mm(p.GetSize().y), p.GetNetname())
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

    json.dump(
        {"final": dict(cf), "sig": sig, "gnd": by.get("GND", 0), "p3v3": by.get("+3V3", 0), "plots": plots, "fences": fk},
        open(WORK / "report.json", "w"),
        indent=2,
    )
    log("done")


if __name__ == "__main__":
    main()
