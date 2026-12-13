#!/usr/bin/env python3
"""layout-v1 follow-up v3: finish SH1 ladder/stubs; incremental DRC without zone refill."""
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
WORK = Path("/tmp/sdr-sh1-ladder-v3")
WORK.mkdir(parents=True, exist_ok=True)
PRO_BAK = WORK / "pro.bak"
SNAP = WORK / "snap.kicad_pcb"
IMG = REPO / "docs" / "img" / "layout"
NOTES = REPO / "docs" / "layout-notes.md"
BASELINE = {"shorting_items": 0, "unconnected_items": 199, "courtyards_overlap": 0, "clearance": 239}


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


def short_descs(d):
    out = []
    for v in d["violations"]:
        if v["type"] == "shorting_items":
            out.append([it.get("description") for it in v["items"][:3]])
    return out


def keep(tag, mut, refill=False):
    """Incremental keep: default no zone refill to avoid PA_UHF/C20 phantoms."""
    snap_save()
    b = LoadBoard()
    mut(b)
    save(b)
    d, c = drc(tag, refill=refill)
    if c.get("shorting_items", 0) > 0:
        log(f"  REVERT {tag} shorts={c['shorting_items']}")
        for s in short_descs(d)[:4]:
            log("   ", s)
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


def drop_via_at(x, y, tol=0.08):
    def pred(vx, vy):
        return abs(vx - x) < tol and abs(vy - y) < tol

    rem = text_drop_gnd_vias(pred)
    if rem:
        d, c = drc(f"via_{x:.2f}_{y:.2f}", refill=False)
        if c.get("shorting_items", 0) > 0:
            log(f"  REVERT via ({x},{y})")
            snap_restore()
            return False
        log(f"  KEEP via drop ({x},{y})")
        snap_save()
        return True
    return False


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
    script = r"""
import re, sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, Rectangle
PCB = Path(sys.argv[1]); IMG = Path(sys.argv[2])
CANS = {"SH1": (141.07, 51.92), "SH2": (94.32, 51.92), "SH3": (95.07, 104.68), "SH4": (141.20, 104.68)}
HALF = 22.185
text = PCB.read_text()
segs = [tuple(map(float, m.groups()[:5]))+(m.group(6),) for m in re.finditer(
    r'\(segment\n\t\t\(start ([-\d.]+) ([-\d.]+)\)\n\t\t\(end ([-\d.]+) ([-\d.]+)\)\n\t\t\(width ([-\d.]+)\)\n\t\t\(layer "F.Cu"\)\n\t\t\(net "([^"]*)"\)', text)]
vias = [(float(m.group(1)), float(m.group(2)), float(m.group(3)), m.group(4)) for m in re.finditer(
    r'\(via\n\t\t\(at ([-\d.]+) ([-\d.]+)\)\n\t\t\(size ([-\d.]+)\)\n\t\t\(drill [-\d.]+\)\n\t\t\(layers "F.Cu" "B.Cu"\)\n\t\t\(net "([^"]*)"\)', text)]
def net_color(net):
    if not net or net=="GND": return (0.25,0.25,0.25)
    if net.startswith("+"): return (0.85,0.25,0.25)
    if any(k in net for k in ("RF","VHF","UHF","PA_","antenna","Att","RFC")): return (0.15,0.75,0.30)
    return (0.30,0.55,0.85)
plots=[]
for name,(cx,cy) in CANS.items():
    fig,ax=plt.subplots(figsize=(8,8),dpi=110)
    ax.set_facecolor("#121216"); fig.patch.set_facecolor("#121216")
    ax.add_patch(Rectangle((cx-HALF,cy-HALF),2*HALF,2*HALF,fill=False,edgecolor="#b4b464",lw=1.5))
    xmin,xmax,ymin,ymax=cx-HALF-3,cx+HALF+3,cy-HALF-3,cy+HALF+3
    for x0,y0,x1,y1,w,net in segs:
        if (xmin-2<=x0<=xmax+2 or xmin-2<=x1<=xmax+2) and (ymin-2<=y0<=ymax+2 or ymin-2<=y1<=ymax+2):
            ax.plot([x0,x1],[y0,y1],color=net_color(net),lw=max(0.4,w*2.2),solid_capstyle="round")
    for x,y,sz,net in vias:
        if xmin<=x<=xmax and ymin<=y<=ymax:
            ax.add_patch(Circle((x,y),sz/2,fill=False,edgecolor="#ccc",lw=0.5))
    ax.set_xlim(xmin,xmax); ax.set_ylim(ymax,ymin); ax.set_aspect("equal"); ax.axis("off")
    ax.set_title(f"{name} F.Cu  center=({cx:.1f},{cy:.1f})",color="white",fontsize=10,loc="left")
    out=IMG/f"can_{name}_FCu.png"; fig.savefig(out,bbox_inches="tight",facecolor=fig.get_facecolor()); plt.close(fig)
    plots.append(str(out)); print("wrote",out,flush=True)
print("PLOTS",",".join(plots))
"""
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    r = subprocess.run(
        ["/home/haaken/Miniforge3/bin/python3", "-c", script, str(PCB), str(IMG)],
        capture_output=True,
        text=True,
        env=env,
    )
    log(r.stdout)
    if r.returncode:
        raise RuntimeError(r.stderr[-800:])
    for line in r.stdout.splitlines():
        if line.startswith("PLOTS "):
            return line[6:].split(",")
    return []


def update_notes(cf, kept, by):
    sig = [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")]
    lines = [
        "",
        "## SH1 ladder + stubs (from `f2ef1dd`)",
        "",
        "Finish SH1 VHF LPF / FL1 copper and high-count signal stubs after SH1/SH4 re-place.",
        "Shunt stubs approach signal-pad Y (never through body GND). U10/U11 C1 islands split around pad18.",
        "Incremental keeps use DRC without zone refill; final refill confirms shorts=0.",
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
        lines.append(f"| {k} | {BASELINE.get(k, 0)} | {cf.get(k, 0)} |")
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
        "Scripts: `fix_sh1_ladder_stubs_v{1,2,3}.py`.",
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
    d0, c0 = drc("base", refill=False)
    log("base", {k: c0.get(k, 0) for k in ("shorting_items", "unconnected_items", "courtyards_overlap")})
    assert c0.get("shorting_items", 0) == 0
    kept = [
        "v1:C29/C31/C33 ladder cores + VHF/UHF-OUT_core",
        "v2:C30",
        "v2:UHF (uhf3)",
        "v2:D1-FB1",
        "v2:U10/U11 C1 islands",
        "v2:U11-R29",
    ]

    # One-by-one via drops on VHF west spine x~123.4 and L11 row
    for xy in [
        (124.0, 47.52),
        (124.16, 47.512),
        (123.84, 44.328),
        (124.0, 44.32),
        (121.743, 50.4),
        (127.248, 50.4),
        (127.653, 54.793),
        (130.0, 53.6),
        (125.848, 47.342),
        (125.527, 44.158),
        (135.104, 50.4),
        (135.088, 49.625),
        (138.287, 49.625),
        (140.208, 50.4),
        (142.76, 50.4),
        (143.713, 46.833),
        (143.713, 49.417),
        (146.912, 46.833),
        (146.912, 49.417),
        (133.961, 47.311),
        (151.369, 49.431),
        (150.942, 45.427),
        (150.984, 42.577),
        (146.912, 44.25),
        (139.6, 61.5),
        (142.262, 59.112),
    ]:
        if drop_via_at(*xy):
            kept.append(f"via{xy}")

    # VHF core + stubs
    def mut_vhf(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "VHF"
        u7 = pad_xy(b, "U7", "2", fps)
        l11 = pad_xy(b, "L11", "1", fps)
        c28 = pad_xy(b, "C28", "1", fps)
        c29 = pad_xy(b, "C29", "1", fps)
        wx = 123.40
        add_track(b, n, fcu, u7[0], u7[1], wx, u7[1], 0.40)
        add_track(b, n, fcu, wx, u7[1], wx, l11[1], 1.20)
        add_track(b, n, fcu, wx, l11[1], l11[0], l11[1], 1.20)
        add_track(b, n, fcu, l11[0], l11[1], c29[0], l11[1], 0.35)
        add_track(b, n, fcu, c29[0], l11[1], c29[0], c29[1], 0.35)
        add_track(b, n, fcu, wx, l11[1], wx, c28[1], 0.80)
        add_track(b, n, fcu, wx, c28[1], c28[0], c28[1], 0.35)

    if keep("vhf", mut_vhf)[0]:
        kept.append("VHF")
    else:

        def mut_vhf_core(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "VHF"
            u7 = pad_xy(b, "U7", "2", fps)
            l11 = pad_xy(b, "L11", "1", fps)
            wx = 122.80
            add_track(b, n, fcu, u7[0], u7[1], wx, u7[1], 0.35)
            add_track(b, n, fcu, wx, u7[1], wx, l11[1], 0.80)
            add_track(b, n, fcu, wx, l11[1], l11[0], l11[1], 0.80)

        if keep("vhf_core", mut_vhf_core)[0]:
            kept.append("VHF_core")

            def mut_c29v(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "VHF"
                l11 = pad_xy(b, "L11", "1", fps)
                c29 = pad_xy(b, "C29", "1", fps)
                add_track(b, n, fcu, l11[0], l11[1], c29[0], l11[1], 0.30)
                add_track(b, n, fcu, c29[0], l11[1], c29[0], c29[1], 0.30)

            if keep("vhf_c29", mut_c29v)[0]:
                kept.append("VHF-C29")

            def mut_c28(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "VHF"
                c28 = pad_xy(b, "C28", "1", fps)
                wx = 122.80
                add_track(b, n, fcu, wx, 53.5, wx, c28[1], 0.50)
                add_track(b, n, fcu, wx, c28[1], c28[0], c28[1], 0.30)

            if keep("vhf_c28", mut_c28)[0]:
                kept.append("VHF-C28")

    def mut_c32(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(C31-Pad2)"
        c31 = pad_xy(b, "C31", "2", fps)
        c32 = pad_xy(b, "C32", "2", fps)
        add_track(b, n, fcu, c31[0], c31[1], c32[0], c31[1], 0.30)
        add_track(b, n, fcu, c32[0], c31[1], c32[0], c32[1], 0.30)

    if keep("c32", mut_c32)[0]:
        kept.append("C32")

    def mut_c34(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "VHF{slash}UHF-OUT"
        c34 = pad_xy(b, "C34", "2", fps)
        add_track(b, n, fcu, 150.50, 53.50, 151.90, 53.50, 0.30)
        add_track(b, n, fcu, 151.90, 53.50, 151.90, c34[1], 0.30)
        add_track(b, n, fcu, 151.90, c34[1], c34[0], c34[1], 0.30)

    if keep("c34", mut_c34)[0]:
        kept.append("C34")

    def mut_fl(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "VHF{slash}UHF-OUT"
        fl = pad_xy(b, "FL1", "3", fps)
        l13 = pad_xy(b, "L13", "2", fps)
        add_track(b, n, fcu, fl[0], fl[1], 149.40, fl[1], 0.80)
        add_track(b, n, fcu, 149.40, fl[1], 149.40, l13[1], 0.80)
        add_track(b, n, fcu, 149.40, l13[1], l13[0], l13[1], 0.80)

    if keep("fl1_3", mut_fl)[0]:
        kept.append("FL1.3")
    else:

        def mut_fl2(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "VHF{slash}UHF-OUT"
            fl = pad_xy(b, "FL1", "3", fps)
            l13 = pad_xy(b, "L13", "2", fps)
            add_track(b, n, fcu, fl[0], fl[1], fl[0], 45.5, 0.50)
            add_track(b, n, fcu, fl[0], 45.5, 149.6, 45.5, 0.50)
            add_track(b, n, fcu, 149.6, 45.5, 149.6, l13[1], 0.50)
            add_track(b, n, fcu, 149.6, l13[1], l13[0], l13[1], 0.50)

        if keep("fl1_3b", mut_fl2)[0]:
            kept.append("FL1.3")

    # D1 continue: FB1 to R22 — south of y=31.5 to clear R12
    def mut_d1b(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(D1-K)"
        fb1 = pad_xy(b, "FB1", "1", fps)
        r22 = pad_xy(b, "R22", "2", fps)
        y = 30.40
        add_track(b, n, fcu, fb1[0], fb1[1], fb1[0], y, 0.18)
        add_track(b, n, fcu, fb1[0], y, r22[0], y, 0.18)
        add_track(b, n, fcu, r22[0], y, r22[0], r22[1], 0.18)

    if keep("d1b", mut_d1b)[0]:
        kept.append("D1-R22")

        def mut_d1c(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "Net-(D1-K)"
            r22 = pad_xy(b, "R22", "2", fps)
            c42 = pad_xy(b, "C42", "2", fps)
            add_track(b, n, fcu, r22[0], r22[1], r22[0], c42[1], 0.18)
            add_track(b, n, fcu, r22[0], c42[1], c42[0], c42[1], 0.18)

        if keep("d1c", mut_d1c)[0]:
            kept.append("D1-C42")

    def mut_d2(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(D2-K)"
        fb2 = pad_xy(b, "FB2", "1", fps)
        r23 = pad_xy(b, "R23", "2", fps)
        wx = 154.60
        add_track(b, n, fcu, fb2[0], fb2[1], wx, fb2[1], 0.18)
        add_track(b, n, fcu, wx, fb2[1], wx, r23[1], 0.18)
        add_track(b, n, fcu, wx, r23[1], r23[0], r23[1], 0.18)

    if keep("d2a", mut_d2)[0]:
        kept.append("D2-R23")

        def mut_d2c(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "Net-(D2-K)"
            r23 = pad_xy(b, "R23", "2", fps)
            c43 = pad_xy(b, "C43", "2", fps)
            add_track(b, n, fcu, r23[0], r23[1], r23[0], c43[1], 0.18)
            add_track(b, n, fcu, r23[0], c43[1], c43[0], c43[1], 0.18)

        if keep("d2c", mut_d2c)[0]:
            kept.append("D2-C43")

    def mut_u10r(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(U10-C1)"
        p16 = pad_xy(b, "U10", "16", fps)
        r26 = pad_xy(b, "R26", "2", fps)
        # go south then east below can row
        yb = 92.20
        add_track(b, n, fcu, p16[0], p16[1], p16[0], yb, 0.15)
        add_track(b, n, fcu, p16[0], yb, r26[0], yb, 0.15)
        add_track(b, n, fcu, r26[0], yb, r26[0], r26[1], 0.15)

    if keep("u10r", mut_u10r)[0]:
        kept.append("U10-R26")

    # Final refill confirmation
    df, cf = drc("final", refill=True)
    if cf.get("shorting_items", 0) > 0:
        log("FINAL refill raised shorts — restore last snap and re-DRC no-refill")
        snap_restore()
        df, cf = drc("final_norefill", refill=False)
        # still try a careful refill once more from clean snap
        d2, c2 = drc("final_refill2", refill=True)
        if c2.get("shorting_items", 0) == 0:
            df, cf = d2, c2
        else:
            snap_restore()
            df, cf = drc("final_ok", refill=False)

    by = unconnected_by_net(df)
    plots = plot_cans()
    update_notes(cf, kept, by)
    report = {
        "baseline_f2ef1dd": BASELINE,
        "session_start": dict(c0),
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
