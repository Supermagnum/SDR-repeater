#!/usr/bin/env python3
"""layout-v1: TX path (U5-RFC/RF_OUT) + remaining stubs + GND/+3V3 vias. Shorts=0."""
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
WORK = Path("/tmp/sdr-tx-path-v1")
WORK.mkdir(parents=True, exist_ok=True)
PRO_BAK = WORK / "pro.bak"
SNAP = WORK / "snap.kicad_pcb"
IMG = REPO / "docs" / "img" / "layout"
NOTES = REPO / "docs" / "layout-notes.md"
CANS = {"SH1": (141.07, 51.92), "SH2": (94.32, 51.92), "SH3": (95.07, 104.68), "SH4": (141.20, 104.68)}
HALF = 22.185
BASELINE = {"shorting_items": 0, "unconnected_items": 171, "courtyards_overlap": 0, "clearance": 254}

# widths
W_RF = 1.20  # RF_50 / RF_50_LONG
W_RF_TAP = 0.40
W_HP = 0.65  # +5V high-power
W_SIG = 0.20
W_VIA_DRILL = 0.30
W_VIA_SIZE = 0.60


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


def add_via(b, net, x, y, layers=("F.Cu", "B.Cu")):
    """Through via F.Cu-B.Cu (hits In2 GND / In3 +3V3 pours)."""
    v = pcbnew.PCB_VIA(b)
    v.SetNet(ni(b, net))
    v.SetPosition(V(x, y))
    v.SetDrill(mm(W_VIA_DRILL))
    v.SetWidth(mm(W_VIA_SIZE))
    top = b.GetLayerID(layers[0])
    bot = b.GetLayerID(layers[1])
    v.SetLayerPair(top, bot)
    b.Add(v)
    return v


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


def keep(tag, mut):
    """Strict keep: no-refill then refill must both show shorts=0."""
    snap_save()
    b = LoadBoard()
    mut(b)
    save(b)
    d, c = drc(tag, refill=False)
    if c.get("shorting_items", 0) > 0:
        log(f"  REVERT {tag} shorts={c['shorting_items']}")
        for v in d["violations"]:
            if v["type"] == "shorting_items":
                log("   ", [it.get("description") for it in v["items"][:3]])
        snap_restore()
        return False, c
    d2, c2 = drc(f"{tag}_rf", refill=True)
    if c2.get("shorting_items", 0) > 0:
        log(f"  REVERT {tag} refill-shorts={c2['shorting_items']}")
        for v in d2["violations"]:
            if v["type"] == "shorting_items":
                log("   ", [it.get("description") for it in v["items"][:3]])
        snap_restore()
        return False, c2
    log(f"  KEEP {tag} unc={c2['unconnected_items']} clr={c2.get('clearance',0)}")
    snap_save()
    return True, c2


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
segs = [tuple(map(float, m.groups()[:5])) + (m.group(6),) for m in re.finditer(
    r'\(segment\n\t\t\(start ([-\d.]+) ([-\d.]+)\)\n\t\t\(end ([-\d.]+) ([-\d.]+)\)\n\t\t\(width ([-\d.]+)\)\n\t\t\(layer "F.Cu"\)\n\t\t\(net "([^"]*)"\)', text)]
vias = [(float(m.group(1)), float(m.group(2)), float(m.group(3)), m.group(4)) for m in re.finditer(
    r'\(via\n\t\t\(at ([-\d.]+) ([-\d.]+)\)\n\t\t\(size ([-\d.]+)\)\n\t\t\(drill [-\d.]+\)\n\t\t\(layers "F.Cu" "B.Cu"\)\n\t\t\(net "([^"]*)"\)', text)]
def nc(n):
    if not n or n == "GND": return (0.25, 0.25, 0.25)
    if n.startswith("+"): return (0.85, 0.25, 0.25)
    if any(k in n for k in ("RF", "VHF", "UHF", "PA_", "antenna", "Att", "RFC")): return (0.15, 0.75, 0.30)
    return (0.30, 0.55, 0.85)
plots = []
for name, (cx, cy) in CANS.items():
    fig, ax = plt.subplots(figsize=(8, 8), dpi=110)
    ax.set_facecolor("#121216"); fig.patch.set_facecolor("#121216")
    ax.add_patch(Rectangle((cx - HALF, cy - HALF), 2 * HALF, 2 * HALF, fill=False, edgecolor="#b4b464", lw=1.5))
    xmin, xmax, ymin, ymax = cx - HALF - 3, cx + HALF + 3, cy - HALF - 3, cy + HALF + 3
    for x0, y0, x1, y1, w, net in segs:
        if (xmin - 2 <= x0 <= xmax + 2 or xmin - 2 <= x1 <= xmax + 2) and (ymin - 2 <= y0 <= ymax + 2 or ymin - 2 <= y1 <= ymax + 2):
            ax.plot([x0, x1], [y0, y1], color=nc(net), lw=max(0.4, w * 2.2), solid_capstyle="round")
    for x, y, sz, net in vias:
        if xmin <= x <= xmax and ymin <= y <= ymax:
            ax.add_patch(Circle((x, y), sz / 2, fill=False, edgecolor="#ccc", lw=0.5))
    ax.set_xlim(xmin, xmax); ax.set_ylim(ymax, ymin); ax.set_aspect("equal"); ax.axis("off")
    ax.set_title(f"{name} F.Cu  center=({cx:.1f},{cy:.1f})", color="white", fontsize=10, loc="left")
    out = IMG / f"can_{name}_FCu.png"
    fig.savefig(out, bbox_inches="tight", facecolor=fig.get_facecolor()); plt.close(fig)
    plots.append(str(out)); print("wrote", out, flush=True)
print("PLOTS", ",".join(plots))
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


def sh4_pa_match_report(b):
    """Confirm PA_MATCH first hops ≤5 mm."""
    fps = fps_map(b)
    u2 = fps["U2"]
    hops = []
    for ref, pn in [("C20", "2"), ("C21", "2"), ("L8", "1"), ("L7", "2")]:
        px, py = pad_xy(b, ref, pn, fps)
        for up in u2.Pads():
            if up.GetNetname() == "Net-(C20-Pad2)" and up.GetNumber() in ("9", "10"):
                d = hypot(to_mm(up.GetPosition().x), to_mm(up.GetPosition().y), px, py)
                hops.append((f"U2.p{up.GetNumber()}-{ref}.p{pn}", d))
    mx = max(d for _, d in hops) if hops else 99
    return hops, mx


def update_notes(c0, cf, kept, by, hops, hop_max):
    sig = [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")]
    lines = [
        "",
        "## TX path + stubs (from `f01f9f1`)",
        "",
        "SH4 VHF PA match already tight around U2 (reuse from SH1/SH4 re-place).",
        f"PA_MATCH max first-hop **{hop_max:.2f} mm** (limit 5 mm).",
        "",
        "### PA_MATCH hops",
        "",
        "| Hop | mm |",
        "|-----|---:|",
    ]
    for name, d in sorted(hops, key=lambda x: x[1]):
        lines.append(f"| `{name}` | {d:.2f} |")
    lines += [
        "",
        "Route Net-(U5-RFC) / RF_OUT at RF_50_LONG 1.20 mm, then control/+5V stubs,",
        "then GND vias to In2 and +3V3 vias to In3 zone (one pad at a time, drop on short).",
        "",
        "### Before → after",
        "",
        "| Type | Before (`f01f9f1`) | After |",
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
        "Script: `PCB/sdr-repeater/scripts/fix_tx_path_stubs_v1.py`.",
        "Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.",
        "",
    ]
    text = NOTES.read_text()
    marker = "## TX path + stubs (from `f01f9f1`)"
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    NOTES.write_text(text + "\n".join(lines))


def main():
    shutil.copy2(PRO, PRO_BAK)
    snap_save()
    d0, c0 = drc("base", refill=True)
    log("base", {k: c0.get(k, 0) for k in ("shorting_items", "unconnected_items", "courtyards_overlap", "clearance")})
    assert c0.get("shorting_items", 0) == 0
    kept = []

    b = LoadBoard()
    hops, hop_max = sh4_pa_match_report(b)
    log(f"SH4 PA_MATCH max first-hop={hop_max:.3f} mm")
    for n, d in hops:
        log(f"  {n}: {d:.3f}")
    if hop_max > 5.0:
        # L7 choke south of U2: micro-nudge north so both PA pins ≤5 mm
        def mut_l7(b):
            fps = fps_map(b)
            fp = fps["L7"]
            c = fp.GetPosition()
            fp.SetPosition(V(to_mm(c.x), 110.80))

        if keep("l7_nudge", mut_l7)[0]:
            kept.append("L7 nudge north")
            def mut_l7_stub(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "Net-(C20-Pad2)"
                l7_2 = pad_xy(b, "L7", "2", fps)
                l8 = pad_xy(b, "L8", "1", fps)
                add_track(b, n, fcu, l8[0], l8[1], l7_2[0], l8[1], 0.72)
                add_track(b, n, fcu, l7_2[0], l8[1], l7_2[0], l7_2[1], 0.72)
                # L7.p1 to L6.p2 on Net-(L6-Pad2)
                n2 = "Net-(L6-Pad2)"
                l7_1 = pad_xy(b, "L7", "1", fps)
                l6 = pad_xy(b, "L6", "2", fps)
                add_track(b, n2, fcu, l7_1[0], l7_1[1], l7_1[0], l6[1], 0.72)
                add_track(b, n2, fcu, l7_1[0], l6[1], l6[0], l6[1], 0.72)

            keep("l7_stub", mut_l7_stub)
        hops, hop_max = sh4_pa_match_report(LoadBoard())
        log(f"SH4 PA_MATCH after nudge max={hop_max:.3f} mm")
        for n, d in hops:
            log(f"  {n}: {d:.3f}")
    assert hop_max <= 5.01, f"PA_MATCH too long: {hop_max}"
    kept.append(f"SH4_PA_MATCH_ok(max={hop_max:.2f}mm)")

    fcu = None  # set per mut via board

    # --- Net-(U5-RFC): R16-R17 local, then U5.p28 long RF to R16 ---
    def mut_rfc_local(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(U5-RFC)"
        r16 = pad_xy(b, "R16", "2", fps)
        r17 = pad_xy(b, "R17", "2", fps)
        add_track(b, n, fcu, r16[0], r16[1], r17[0], r17[1], W_RF_TAP)

    if keep("rfc_local", mut_rfc_local)[0]:
        kept.append("U5-RFC R16-R17")

        def mut_rfc_long(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "Net-(U5-RFC)"
            u5 = pad_xy(b, "U5", "28", fps)
            r16 = pad_xy(b, "R16", "2", fps)
            # east of U5, north along can corridor, east to R16 — stay clear of PA alleys
            # U5.p28 (105.32,112.99) -> north of SH3 then east above SH1 to y=34
            x1 = 110.50
            y_mid = 120.50
            x2 = 144.01
            add_track(b, n, fcu, u5[0], u5[1], u5[0], y_mid, W_RF)
            add_track(b, n, fcu, u5[0], y_mid, x2, y_mid, W_RF)
            add_track(b, n, fcu, x2, y_mid, x2, r16[1], W_RF)
            add_track(b, n, fcu, x2, r16[1], r16[0], r16[1], W_RF_TAP)

        if keep("rfc_long", mut_rfc_long)[0]:
            kept.append("U5-RFC long")
        else:

            def mut_rfc_long2(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "Net-(U5-RFC)"
                u5 = pad_xy(b, "U5", "28", fps)
                r16 = pad_xy(b, "R16", "2", fps)
                # west then south around board edge? try east-south via x=155
                add_track(b, n, fcu, u5[0], u5[1], 112.0, u5[1], W_RF_TAP)
                add_track(b, n, fcu, 112.0, u5[1], 112.0, 118.0, W_RF)
                add_track(b, n, fcu, 112.0, 118.0, 155.0, 118.0, W_RF)
                add_track(b, n, fcu, 155.0, 118.0, 155.0, r16[1], W_RF)
                add_track(b, n, fcu, 155.0, r16[1], r16[0], r16[1], W_RF_TAP)

            if keep("rfc_long2", mut_rfc_long2)[0]:
                kept.append("U5-RFC long")

    # --- RF_OUT: R15-R17 local, then U12.p30 long ---
    def mut_rfout_local(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "RF_OUT"
        r15 = pad_xy(b, "R15", "2", fps)
        r17 = pad_xy(b, "R17", "1", fps)
        add_track(b, n, fcu, r15[0], r15[1], r17[0], r17[1], W_RF_TAP)

    if keep("rfout_local", mut_rfout_local)[0]:
        kept.append("RF_OUT R15-R17")

        def mut_rfout_long(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "RF_OUT"
            u12 = pad_xy(b, "U12", "30", fps)
            r15 = pad_xy(b, "R15", "2", fps)
            # U12 south edge (100.75,97.95) -> west corridor then north to R15 (141.51,34)
            # go south of U12, east along y=90, north at x=141.5
            add_track(b, n, fcu, u12[0], u12[1], u12[0], 90.0, W_RF_TAP)
            add_track(b, n, fcu, u12[0], 90.0, 141.51, 90.0, W_RF)
            add_track(b, n, fcu, 141.51, 90.0, 141.51, r15[1], W_RF)
            add_track(b, n, fcu, 141.51, r15[1], r15[0], r15[1], W_RF_TAP)

        if keep("rfout_long", mut_rfout_long)[0]:
            kept.append("RF_OUT long")
        else:

            def mut_rfout_long2(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "RF_OUT"
                u12 = pad_xy(b, "U12", "30", fps)
                r15 = pad_xy(b, "R15", "2", fps)
                # east then north outside cans at x=160
                add_track(b, n, fcu, u12[0], u12[1], u12[0], 92.5, W_RF_TAP)
                add_track(b, n, fcu, u12[0], 92.5, 160.0, 92.5, W_RF)
                add_track(b, n, fcu, 160.0, 92.5, 160.0, r15[1], W_RF)
                add_track(b, n, fcu, 160.0, r15[1], r15[0], r15[1], W_RF)

            if keep("rfout_long2", mut_rfout_long2)[0]:
                kept.append("RF_OUT long")

    # --- +5V stubs (high-power 0.65) ---
    def mut_5v_c22(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "+5V"
        c22 = pad_xy(b, "C22", "2", fps)
        r8 = pad_xy(b, "R8", "1", fps)
        # C22 to R8 and to nearby via area / Q6
        add_track(b, n, fcu, c22[0], c22[1], r8[0], c22[1], W_HP)
        add_track(b, n, fcu, r8[0], c22[1], r8[0], r8[1], W_HP)

    if keep("5v_c22", mut_5v_c22)[0]:
        kept.append("+5V C22-R8")

    def mut_5v_q6(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "+5V"
        q6 = pad_xy(b, "Q6", "2", fps)
        c22 = pad_xy(b, "C22", "2", fps)
        add_track(b, n, fcu, q6[0], q6[1], q6[0], c22[1], W_HP)
        add_track(b, n, fcu, q6[0], c22[1], c22[0], c22[1], W_HP)

    if keep("5v_q6", mut_5v_q6)[0]:
        kept.append("+5V Q6-C22")

    def mut_5v_fb4(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        fps = fps_map(b)
        n = "+5V"
        fb4 = pad_xy(b, "FB4", "1", fps)
        # stub to existing via near FB4 (39.975/41.8, 104.2) or drop via
        add_track(b, n, fcu, fb4[0], fb4[1], fb4[0], 104.20, W_HP)
        add_track(b, n, fcu, fb4[0], 104.20, 39.975, 104.20, W_HP)

    if keep("5v_fb4", mut_5v_fb4)[0]:
        kept.append("+5V FB4")

    # --- BAND_SEL: U5-U7-U8-J2 ---
    def mut_band_u5_u7(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "BAND_SEL"
        u5 = pad_xy(b, "U5", "13", fps)
        u7 = pad_xy(b, "U7", "13", fps)
        # U5 north row to U7 south row — dogleg west of PA
        add_track(b, n, fcu, u5[0], u5[1], 114.0, u5[1], W_SIG)
        add_track(b, n, fcu, 114.0, u5[1], 114.0, u7[1], W_SIG)
        add_track(b, n, fcu, 114.0, u7[1], u7[0], u7[1], W_SIG)

    if keep("band_u5u7", mut_band_u5_u7)[0]:
        kept.append("BAND_SEL U5-U7")

        def mut_band_u8(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "BAND_SEL"
            u7 = pad_xy(b, "U7", "13", fps)
            u8 = pad_xy(b, "U8", "13", fps)
            add_track(b, n, fcu, u7[0], u7[1], u7[0], 62.312, W_SIG)
            add_track(b, n, fcu, u7[0], 62.312, u8[0], 62.312, W_SIG)
            add_track(b, n, fcu, u8[0], 62.312, u8[0], u8[1], W_SIG)

        if keep("band_u8", mut_band_u8)[0]:
            kept.append("BAND_SEL U7-U8")

        def mut_band_j2(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "BAND_SEL"
            u5 = pad_xy(b, "U5", "13", fps)
            # J2 C11 at (37.62, 92.17)
            j2x, j2y = 37.62, 92.17
            add_track(b, n, fcu, u5[0], u5[1], u5[0], j2y, W_SIG)
            add_track(b, n, fcu, u5[0], j2y, j2x, j2y, W_SIG)

        if keep("band_j2", mut_band_j2)[0]:
            kept.append("BAND_SEL J2")

    # --- RF_PA_ENABLE_VHF: Q4-Q5-R6-J2 ---
    def mut_paen_q(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "RF_PA_ENABLE_VHF"
        q4 = pad_xy(b, "Q4", "1", fps)
        q5 = pad_xy(b, "Q5", "1", fps)
        add_track(b, n, fcu, q4[0], q4[1], q4[0], 95.5, W_SIG)
        add_track(b, n, fcu, q4[0], 95.5, q5[0], 95.5, W_SIG)
        add_track(b, n, fcu, q5[0], 95.5, q5[0], q5[1], W_SIG)

    if keep("paen_q", mut_paen_q)[0]:
        kept.append("RF_PA_ENABLE_VHF Q4-Q5")

        def mut_paen_r6(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "RF_PA_ENABLE_VHF"
            q4 = pad_xy(b, "Q4", "1", fps)
            r6 = pad_xy(b, "R6", "1", fps)
            add_track(b, n, fcu, q4[0], q4[1], r6[0], q4[1], W_SIG)
            add_track(b, n, fcu, r6[0], q4[1], r6[0], r6[1], W_SIG)

        if keep("paen_r6", mut_paen_r6)[0]:
            kept.append("RF_PA_ENABLE_VHF R6")

        def mut_paen_j2(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "RF_PA_ENABLE_VHF"
            q4 = pad_xy(b, "Q4", "1", fps)
            j2x, j2y = 37.62, 89.63
            add_track(b, n, fcu, q4[0], q4[1], q4[0], j2y, W_SIG)
            add_track(b, n, fcu, q4[0], j2y, j2x, j2y, W_SIG)

        if keep("paen_j2", mut_paen_j2)[0]:
            kept.append("RF_PA_ENABLE_VHF J2")

    # --- EN nets U1/U2 ---
    def mut_en(name, chip, cpad, rref, rpad, c_ref, c_num):
        def mut(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            u = pad_xy(b, chip, cpad, fps)
            r = pad_xy(b, rref, rpad, fps)
            c = pad_xy(b, c_ref, c_num, fps)
            # U to C (near) then to R
            add_track(b, name, fcu, u[0], u[1], c[0], u[1], W_SIG)
            add_track(b, name, fcu, c[0], u[1], c[0], c[1], W_SIG)
            add_track(b, name, fcu, c[0], c[1], r[0], c[1], W_SIG)
            add_track(b, name, fcu, r[0], c[1], r[0], r[1], W_SIG)

        return mut

    for tag, args in [
        ("u1en1", ("Net-(U1-V_{EN1})", "U1", "16", "R4", "2", "C2", "1")),
        ("u1en2", ("Net-(U1-V_{EN2})", "U1", "15", "R5", "2", "C4", "1")),
        ("u2en1", ("Net-(U2-V_{EN1})", "U2", "16", "R9", "2", "C16", "1")),
        ("u2en2", ("Net-(U2-V_{EN2})", "U2", "15", "R10", "2", "C18", "1")),
    ]:
        if keep(tag, mut_en(*args))[0]:
            kept.append(args[0])

    # --- U9 AIN ---
    def mut_ain1(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(U9-AIN1)"
        # C59.p2 - R38.p2 local, then to U9.p5
        c59 = pad_xy(b, "C59", "2", fps)
        r38 = pad_xy(b, "R38", "2", fps)
        u9 = pad_xy(b, "U9", "5", fps)
        add_track(b, n, fcu, c59[0], c59[1], r38[0], c59[1], W_SIG)
        add_track(b, n, fcu, r38[0], c59[1], r38[0], r38[1], W_SIG)
        add_track(b, n, fcu, c59[0], c59[1], c59[0], 50.0, W_SIG)
        add_track(b, n, fcu, c59[0], 50.0, u9[0], 50.0, W_SIG)
        add_track(b, n, fcu, u9[0], 50.0, u9[0], u9[1], W_SIG)

    if keep("ain1", mut_ain1)[0]:
        kept.append("U9-AIN1")
    else:

        def mut_ain1a(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "Net-(U9-AIN1)"
            c59 = pad_xy(b, "C59", "2", fps)
            r38 = pad_xy(b, "R38", "2", fps)
            add_track(b, n, fcu, c59[0], c59[1], r38[0], c59[1], W_SIG)
            add_track(b, n, fcu, r38[0], c59[1], r38[0], r38[1], W_SIG)

        if keep("ain1a", mut_ain1a)[0]:
            kept.append("U9-AIN1 local")

            def mut_ain1b(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "Net-(U9-AIN1)"
                c59 = pad_xy(b, "C59", "2", fps)
                u9 = pad_xy(b, "U9", "5", fps)
                add_track(b, n, fcu, c59[0], c59[1], 147.85, c59[1], W_SIG)
                add_track(b, n, fcu, 147.85, c59[1], 147.85, u9[1], W_SIG)
                add_track(b, n, fcu, 147.85, u9[1], u9[0], u9[1], W_SIG)

            if keep("ain1b", mut_ain1b)[0]:
                kept.append("U9-AIN1 U9")

    def mut_ain2(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(U9-AIN2)"
        c61 = pad_xy(b, "C61", "1", fps)
        r40 = pad_xy(b, "R40", "2", fps)
        u9 = pad_xy(b, "U9", "6", fps)
        add_track(b, n, fcu, c61[0], c61[1], r40[0], c61[1], W_SIG)
        add_track(b, n, fcu, r40[0], c61[1], r40[0], r40[1], W_SIG)
        add_track(b, n, fcu, c61[0], c61[1], 152.15, c61[1], W_SIG)
        add_track(b, n, fcu, 152.15, c61[1], 152.15, u9[1], W_SIG)
        add_track(b, n, fcu, 152.15, u9[1], u9[0], u9[1], W_SIG)

    if keep("ain2", mut_ain2)[0]:
        kept.append("U9-AIN2")
    else:

        def mut_ain2a(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "Net-(U9-AIN2)"
            c61 = pad_xy(b, "C61", "1", fps)
            r40 = pad_xy(b, "R40", "2", fps)
            add_track(b, n, fcu, c61[0], c61[1], r40[0], c61[1], W_SIG)
            add_track(b, n, fcu, r40[0], c61[1], r40[0], r40[1], W_SIG)

        if keep("ain2a", mut_ain2a)[0]:
            kept.append("U9-AIN2 local")

            def mut_ain2b(b):
                fcu = b.GetLayerID("F.Cu")
                fps = fps_map(b)
                n = "Net-(U9-AIN2)"
                c61 = pad_xy(b, "C61", "1", fps)
                u9 = pad_xy(b, "U9", "6", fps)
                add_track(b, n, fcu, c61[0], c61[1], u9[0], c61[1], W_SIG)
                add_track(b, n, fcu, u9[0], c61[1], u9[0], u9[1], W_SIG)

            if keep("ain2b", mut_ain2b)[0]:
                kept.append("U9-AIN2 U9")

    # --- RF_ATT_DATA: U10-U11-J2 ---
    def mut_attd(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "RF_ATT_DATA"
        u10 = pad_xy(b, "U10", "3", fps)
        u11 = pad_xy(b, "U11", "3", fps)
        add_track(b, n, fcu, u10[0], u10[1], u10[0], 96.0, W_SIG)
        add_track(b, n, fcu, u10[0], 96.0, u11[0], 96.0, W_SIG)
        add_track(b, n, fcu, u11[0], 96.0, u11[0], u11[1], W_SIG)

    if keep("attd", mut_attd)[0]:
        kept.append("RF_ATT_DATA U10-U11")

        def mut_attd_j2(b):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            n = "RF_ATT_DATA"
            u10 = pad_xy(b, "U10", "3", fps)
            j2x, j2y = 35.08, 59.15
            add_track(b, n, fcu, u10[0], u10[1], u10[0], j2y, W_SIG)
            add_track(b, n, fcu, u10[0], j2y, j2x, j2y, W_SIG)

        if keep("attd_j2", mut_attd_j2)[0]:
            kept.append("RF_ATT_DATA J2")

    # --- Net-(R11-Pad2): R11-R13-R15 ---
    def mut_r11(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(R11-Pad2)"
        r11 = pad_xy(b, "R11", "2", fps)
        r15 = pad_xy(b, "R15", "1", fps)
        r13 = pad_xy(b, "R13", "1", fps)
        add_track(b, n, fcu, r11[0], r11[1], r15[0], r11[1], W_SIG)
        add_track(b, n, fcu, r15[0], r11[1], r15[0], r15[1], W_SIG)
        add_track(b, n, fcu, r11[0], r11[1], r13[0], r11[1], W_SIG)
        add_track(b, n, fcu, r13[0], r11[1], r13[0], r13[1], W_SIG)

    if keep("r11", mut_r11)[0]:
        kept.append("Net-(R11-Pad2)")

    # --- Net-(C35-Pad1): R12 ---
    def mut_c35(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(C35-Pad1)"
        r12 = pad_xy(b, "R12", "2", fps)
        c35 = pad_xy(b, "C35", "1", fps)
        add_track(b, n, fcu, r12[0], r12[1], r12[0], 106.68, W_SIG)
        add_track(b, n, fcu, r12[0], 106.68, c35[0], 106.68, W_SIG)
        add_track(b, n, fcu, c35[0], 106.68, c35[0], c35[1], W_SIG)

    if keep("c35", mut_c35)[0]:
        kept.append("Net-(C35-Pad1)")

    # --- RF_PA_ENABLE_UHF Q1-Q2-R1 ---
    def mut_paen_uhf(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "RF_PA_ENABLE_UHF"
        q1 = pad_xy(b, "Q1", "1", fps)
        q2 = pad_xy(b, "Q2", "1", fps)
        r1 = pad_xy(b, "R1", "1", fps)
        add_track(b, n, fcu, q1[0], q1[1], q1[0], 40.5, W_SIG)
        add_track(b, n, fcu, q1[0], 40.5, q2[0], 40.5, W_SIG)
        add_track(b, n, fcu, q2[0], 40.5, q2[0], q2[1], W_SIG)
        add_track(b, n, fcu, q1[0], q1[1], r1[0], q1[1], W_SIG)
        add_track(b, n, fcu, r1[0], q1[1], r1[0], r1[1], W_SIG)

    if keep("paen_uhf", mut_paen_uhf)[0]:
        kept.append("RF_PA_ENABLE_UHF")

    # --- U10-P/S ---
    def mut_ups(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "Net-(U10-P{slash}S)"
        u10 = pad_xy(b, "U10", "13", fps)
        r24 = pad_xy(b, "R24", "2", fps)
        add_track(b, n, fcu, u10[0], u10[1], u10[0], r24[1], W_SIG)
        add_track(b, n, fcu, u10[0], r24[1], r24[0], r24[1], W_SIG)

    if keep("u10ps", mut_ups)[0]:
        kept.append("U10-P/S")

    # --- GND vias: one per unconnected GND pad to In2 ---
    dcur, _ = drc("pre_gnd", refill=False)
    gnd_pads = []
    for u in dcur["unconnected_items"]:
        descs = [it.get("description", "") for it in u.get("items") or []]
        blob = " ".join(descs)
        if "[GND]" not in blob:
            continue
        for it in u.get("items") or []:
            m = re.search(r"Pad (\S+) \[GND\] av (\S+) ", it.get("description", ""))
            if m:
                num, ref = m.group(1), m.group(2)
                pos = it.get("pos") or {}
                gnd_pads.append((ref, num, pos.get("x"), pos.get("y")))

    # unique by ref.pad
    seen = set()
    gnd_unique = []
    for ref, num, x, y in gnd_pads:
        k = (ref, num)
        if k in seen:
            continue
        seen.add(k)
        gnd_unique.append((ref, num, x, y))
    log(f"GND unconnected pads to try: {len(gnd_unique)}")

    gnd_kept = 0
    for i, (ref, num, x, y) in enumerate(gnd_unique[:40]):
        if x is None:
            continue

        def mut_gnd(b, ref=ref, num=num, x=x, y=y):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            try:
                px, py = pad_xy(b, ref, num, fps)
            except KeyError:
                px, py = x, y
            # place via slightly offset from pad center toward free space
            vx, vy = px, py
            add_via(b, "GND", vx, vy, ("F.Cu", "B.Cu"))

        if keep(f"gnd_{ref}_{num}", mut_gnd)[0]:
            kept.append(f"GND via {ref}.{num}")
            gnd_kept += 1
    log(f"GND vias kept: {gnd_kept}")

    # --- +3V3 vias to In3 ---
    dcur, _ = drc("pre_3v3", refill=False)
    p3_pads = []
    for u in dcur["unconnected_items"]:
        for it in u.get("items") or []:
            m = re.search(r"Pad (\S+) \[\+3V3\] av (\S+) ", it.get("description", ""))
            if m:
                num, ref = m.group(1), m.group(2)
                pos = it.get("pos") or {}
                p3_pads.append((ref, num, pos.get("x"), pos.get("y")))
    seen = set()
    p3_unique = []
    for ref, num, x, y in p3_pads:
        k = (ref, num)
        if k in seen:
            continue
        seen.add(k)
        p3_unique.append((ref, num, x, y))
    log(f"+3V3 unconnected pads to try: {len(p3_unique)}")

    p3_kept = 0
    for ref, num, x, y in p3_unique[:40]:
        if x is None:
            continue

        def mut_3v3(b, ref=ref, num=num, x=x, y=y):
            fcu = b.GetLayerID("F.Cu")
            fps = fps_map(b)
            try:
                px, py = pad_xy(b, ref, num, fps)
            except KeyError:
                px, py = x, y
            add_via(b, "+3V3", px, py, ("F.Cu", "B.Cu"))

        if keep(f"p3_{ref}_{num}", mut_3v3)[0]:
            kept.append(f"+3V3 via {ref}.{num}")
            p3_kept += 1
    log(f"+3V3 vias kept: {p3_kept}")

    df, cf = drc("final", refill=True)
    if cf.get("shorting_items", 0) > 0:
        snap_restore()
        df, cf = drc("final_ok", refill=True)
    assert cf.get("shorting_items", 0) == 0

    by = unconnected_by_net(df)
    plots = plot_cans()
    update_notes(c0, cf, kept, by, hops, hop_max)
    report = {
        "baseline": dict(c0),
        "final": dict(cf),
        "kept": kept,
        "pa_match_max": hop_max,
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
