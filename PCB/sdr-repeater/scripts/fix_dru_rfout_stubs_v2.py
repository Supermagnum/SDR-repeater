#!/usr/bin/env python3
"""Continue layout-v1: SH1 3.6 mm spacing, RF_OUT, remaining stubs. Shorts stay 0."""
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
WORK = Path("/tmp/sdr-dru-rfout-v2")
WORK.mkdir(parents=True, exist_ok=True)
PRO_BAK = WORK / "pro.bak"
SNAP = WORK / "snap.kicad_pcb"
IMG = REPO / "docs" / "img" / "layout"
NOTES = REPO / "docs" / "layout-notes.md"
CANS = {"SH1": (141.07, 51.92), "SH2": (94.32, 51.92), "SH3": (95.07, 104.68), "SH4": (141.20, 104.68)}
HALF = 22.185
W_RF = 1.20
W_RF_TAP = 0.40
W_IN3 = 0.21
W_HP = 0.65
W_SIG = 0.20
VIA_DRILL = 0.30
VIA_SIZE = 0.60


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
    r = subprocess.run(cmd, capture_output=True, text=True)
    if refill:
        shutil.copy2(PRO_BAK, PRO)
    if not out.exists():
        raise RuntimeError(f"DRC no JSON {tag}: {r.stderr[-400:]}")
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


def keep(tag, mut):
    snap_save()
    b = LoadBoard()
    mut(b)
    save(b)
    d, c = drc(tag, refill=True)
    if c.get("shorting_items", 0) > 0:
        log(f"  REVERT {tag} shorts={c['shorting_items']}")
        for v in d["violations"]:
            if v["type"] == "shorting_items":
                log("   ", [it.get("description") for it in v["items"][:2]])
                break
        snap_restore()
        return False, c
    if c.get("courtyards_overlap", 0) > 0:
        log(f"  REVERT {tag} courtyards={c['courtyards_overlap']}")
        snap_restore()
        return False, c
    log(
        f"  KEEP {tag} unc={c['unconnected_items']} clr={c.get('clearance', 0)} tw={c.get('track_width', 0)}"
    )
    snap_save()
    return True, c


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


def is_rf_net(name: str) -> bool:
    return any(k in (name or "") for k in ("RF", "VHF", "UHF", "PA_", "antenna", "Att", "RFC"))


def try_pts(tag, net, pts, w=W_SIG, layer="F.Cu"):
    def mut(b, net=net, pts=pts, w=w, layer=layer):
        ly = b.GetLayerID(layer)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            add_track(b, net, ly, x0, y0, x1, y1, w)

    return keep(tag, mut)


def sh1_respace_vhf(b):
    """Move VHF parallel trunk from y=53.5 to y=55.52 (≥3.6 mm from PA_UHF_OUT y=51.92)."""
    fcu = b.GetLayerID("F.Cu")
    target_y = 55.52
    old_y = 53.50
    # Collect VHF F.Cu tracks; rewrite the horizontal at 53.5 and reconnect verticals
    to_remove = []
    segs = []
    for t in b.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T:
            continue
        if t.GetNetname() != "VHF" or t.GetLayer() != fcu:
            continue
        x0, y0 = to_mm(t.GetStart().x), to_mm(t.GetStart().y)
        x1, y1 = to_mm(t.GetEnd().x), to_mm(t.GetEnd().y)
        w = to_mm(t.GetWidth())
        segs.append((t, x0, y0, x1, y1, w))
    for t, x0, y0, x1, y1, w in segs:
        # horizontal at ~53.5 spanning the parallel zone
        if abs(y0 - old_y) < 0.05 and abs(y1 - old_y) < 0.05 and min(x0, x1) < 134 and max(x0, x1) > 122:
            to_remove.append(t)
            continue
        # vertical from 59.25 down to 53.5 at x=122.8
        if abs(x0 - 122.8) < 0.05 and abs(x1 - 122.8) < 0.05:
            if min(y0, y1) < 54 and max(y0, y1) > 58:
                to_remove.append(t)
                continue
        # short necks from 53.5 toward U7 area that need reconnect
        if abs(y0 - old_y) < 0.05 or abs(y1 - old_y) < 0.05:
            # keep pad necks below 50; rewrite those touching the trunk
            if max(y0, y1) < 50:
                continue
            to_remove.append(t)
    for t in to_remove:
        b.Remove(t)
    # New geometry: vertical 59.25→55.52 @122.8, horizontal 122.8→135.21 @55.52,
    # then down to old neck points at 53.5 / 51.3 / 47.23
    add_track(b, "VHF", fcu, 122.80, 59.25, 122.80, target_y, 0.80)
    add_track(b, "VHF", fcu, 122.80, target_y, 135.213, target_y, 1.20)
    # drop to previous neck at (135.213, 53.5) then existing necks
    add_track(b, "VHF", fcu, 135.213, target_y, 135.213, 53.50, 0.40)
    add_track(b, "VHF", fcu, 135.213, 53.50, 133.200, 53.50, 0.25)
    add_track(b, "VHF", fcu, 133.200, 53.50, 133.200, 47.225, 0.25)
    add_track(b, "VHF", fcu, 133.200, 47.225, 132.500, 47.225, 0.25)
    # also restore tiny east stub if needed
    add_track(b, "VHF", fcu, 135.213, 53.50, 135.225, 53.50, 0.30)
    add_track(b, "VHF", fcu, 135.225, 53.50, 135.225, 51.30, 0.30)


def route_rf_out_variants():
    """Try several RF_OUT In3 corridors; return (name, mut) list."""
    variants = []

    def mk_east_high(b):
        # East apron at y≈28.8 (board edge 28.175 — stay ≥29.2), avoid U5-RFC In3 at y=35
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        n = "RF_OUT"
        u12 = pad_xy(b, "U12", "30")
        r15 = pad_xy(b, "R15", "2")
        r17 = pad_xy(b, "R17", "1")
        # local R15-R17
        add_track(b, n, fcu, r15[0], r15[1], r17[0], r17[1], W_RF_TAP)
        v1 = (99.0, 96.0)
        v2 = (141.51, 31.0)
        add_track(b, n, fcu, u12[0], u12[1], u12[0], v1[1], W_RF_TAP)
        add_track(b, n, fcu, u12[0], v1[1], v1[0], v1[1], W_RF_TAP)
        add_via(b, n, *v1)
        # In3: north of U12 → east corridor y=96 → x=175 → south to y=31 → west to v2
        add_track(b, n, in3, v1[0], v1[1], 175.0, v1[1], W_IN3)
        add_track(b, n, in3, 175.0, v1[1], 175.0, v2[1], W_IN3)
        add_track(b, n, in3, 175.0, v2[1], v2[0], v2[1], W_IN3)
        add_via(b, n, *v2)
        add_track(b, n, fcu, v2[0], v2[1], r15[0], v2[1], W_RF_TAP)
        add_track(b, n, fcu, r15[0], v2[1], r15[0], r15[1], W_RF_TAP)
        for x, y in [(99.0, 97.5), (100.5, 96.0), (140.0, 31.0), (143.0, 31.0)]:
            add_via(b, "GND", x, y)

    variants.append(("rfout_east_y31", mk_east_high))

    def mk_east_bare(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        n = "RF_OUT"
        u12 = pad_xy(b, "U12", "30")
        r15 = pad_xy(b, "R15", "2")
        r17 = pad_xy(b, "R17", "1")
        add_track(b, n, fcu, r15[0], r15[1], r17[0], r17[1], W_RF_TAP)
        v1 = (99.0, 96.0)
        v2 = (141.51, 31.0)
        add_track(b, n, fcu, u12[0], u12[1], u12[0], v1[1], W_RF_TAP)
        add_track(b, n, fcu, u12[0], v1[1], v1[0], v1[1], W_RF_TAP)
        add_via(b, n, *v1)
        add_track(b, n, in3, v1[0], v1[1], 175.0, v1[1], W_IN3)
        add_track(b, n, in3, 175.0, v1[1], 175.0, v2[1], W_IN3)
        add_track(b, n, in3, 175.0, v2[1], v2[0], v2[1], W_IN3)
        add_via(b, n, *v2)
        add_track(b, n, fcu, v2[0], v2[1], r15[0], v2[1], W_RF_TAP)
        add_track(b, n, fcu, r15[0], v2[1], r15[0], r15[1], W_RF_TAP)

    variants.append(("rfout_east_bare", mk_east_bare))

    def mk_mid_alley(b):
        # Use alley y=78.5 (between can rows) on In3 then north
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        n = "RF_OUT"
        u12 = pad_xy(b, "U12", "30")
        r15 = pad_xy(b, "R15", "2")
        r17 = pad_xy(b, "R17", "1")
        add_track(b, n, fcu, r15[0], r15[1], r17[0], r17[1], W_RF_TAP)
        v1 = (100.75, 99.5)
        v2 = (141.51, 31.2)
        add_track(b, n, fcu, u12[0], u12[1], v1[0], v1[1], W_RF_TAP)
        add_via(b, n, *v1)
        add_track(b, n, in3, v1[0], v1[1], v1[0], 78.5, W_IN3)
        add_track(b, n, in3, v1[0], 78.5, 160.0, 78.5, W_IN3)
        add_track(b, n, in3, 160.0, 78.5, 160.0, v2[1], W_IN3)
        add_track(b, n, in3, 160.0, v2[1], v2[0], v2[1], W_IN3)
        add_via(b, n, *v2)
        add_track(b, n, fcu, v2[0], v2[1], r15[0], v2[1], W_RF_TAP)
        add_track(b, n, fcu, r15[0], v2[1], r15[0], r15[1], W_RF_TAP)

    variants.append(("rfout_alley", mk_mid_alley))

    def mk_fcu_south(b):
        # Try F.Cu only: U12 south/east around SH4 then north to R15 — narrow tap
        fcu = b.GetLayerID("F.Cu")
        n = "RF_OUT"
        u12 = pad_xy(b, "U12", "30")
        r15 = pad_xy(b, "R15", "2")
        r17 = pad_xy(b, "R17", "1")
        add_track(b, n, fcu, r15[0], r15[1], r17[0], r17[1], W_RF_TAP)
        # U12 east to x=117 (between SH3/SH4), south? U12 is in SH3 — go west then south apron then east
        add_track(b, n, fcu, u12[0], u12[1], 85.0, u12[1], W_RF_TAP)
        add_track(b, n, fcu, 85.0, u12[1], 85.0, 31.2, W_RF_TAP)
        add_track(b, n, fcu, 85.0, 31.2, r15[0], 31.2, W_RF_TAP)
        add_track(b, n, fcu, r15[0], 31.2, r15[0], r15[1], W_RF_TAP)

    variants.append(("rfout_fcu_west", mk_fcu_south))

    return variants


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
        draw.text((8, 24), "green=RF  blue=ctrl  red=pwr", fill=(160, 160, 160))
        out = IMG / f"can_{name}_FCu.png"
        img.save(out)
        written.append(str(out))
        log("wrote", out)
    return written


def update_notes(c0, cf, kept, by, prev_kept):
    sig = [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")]
    all_kept = list(dict.fromkeys(list(prev_kept) + list(kept)))
    lines = [
        "",
        "## DRU + RF_OUT + stubs (from `530c8cd`)",
        "",
        "DRU: 0.20 mm clearance inside `U*` courtyards (priority override); class clearances outside",
        "(class rules exclude U* pairs). Neck width floor only inside `U*`; trunks outside require class width.",
        "No RF-via clearance exception — vias nudged to ≥0.6 mm. QFN footprints: `allow_soldermask_bridges`",
        "(board per-footprint enable, not global demotion). Vias tented both sides.",
        "SH1: VHF parallel trunk re-spaced to ≥3.6 mm from `PA_UHF_OUT` where keep-if-better allowed.",
        "",
        "### Before → after",
        "",
        "| Type | Before (`530c8cd`) | After |",
        "|------|-------------------:|------:|",
    ]
    c_base = {
        "shorting_items": 0,
        "unconnected_items": 122,
        "courtyards_overlap": 0,
        "clearance": 309,
        "track_width": 135,
        "solder_mask_bridge": 199,
        "tracks_crossing": 10,
    }
    for k in (
        "shorting_items",
        "unconnected_items",
        "courtyards_overlap",
        "clearance",
        "track_width",
        "solder_mask_bridge",
        "tracks_crossing",
    ):
        lines.append(f"| {k} | {c_base.get(k, 0)} | {cf.get(k, 0)} |")
    lines += ["", "### Routes / fixes kept", ""]
    for name in all_kept:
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
        "Scripts: `fix_dru_rfout_stubs_v1.py`, `fix_dru_rfout_stubs_v2.py`.",
        "Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.",
        "",
    ]
    text = NOTES.read_text()
    marker = "## DRU + RF_OUT + stubs (from `530c8cd`)"
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    NOTES.write_text(text + "\n".join(lines))
    return all_kept, sig


def main():
    shutil.copy2(PRO, PRO_BAK)
    snap_save()
    d0, c0 = drc("base", refill=True)
    log(
        "base",
        {
            k: c0.get(k, 0)
            for k in (
                "shorting_items",
                "unconnected_items",
                "courtyards_overlap",
                "clearance",
                "track_width",
                "solder_mask_bridge",
            )
        },
    )
    assert c0.get("shorting_items", 0) == 0
    assert c0.get("courtyards_overlap", 0) == 0
    kept = []
    prev_kept = []
    prev_report = Path("/tmp/sdr-dru-rfout-v1/report.json")
    if prev_report.exists():
        prev_kept = json.loads(prev_report.read_text()).get("kept", [])

    # 1) SH1 VHF re-space
    if keep("sh1_vhf", sh1_respace_vhf)[0]:
        kept.append("SH1 VHF trunk y=55.52 (≥3.6 mm from PA_UHF_OUT)")
    else:
        # gentler: only shift horizontal, keep width 0.80
        def mut_soft(b):
            fcu = b.GetLayerID("F.Cu")
            for t in list(b.GetTracks()):
                if t.Type() == pcbnew.PCB_VIA_T:
                    continue
                if t.GetNetname() != "VHF" or t.GetLayer() != fcu:
                    continue
                x0, y0 = to_mm(t.GetStart().x), to_mm(t.GetStart().y)
                x1, y1 = to_mm(t.GetEnd().x), to_mm(t.GetEnd().y)
                if abs(y0 - 53.5) < 0.05 and abs(y1 - 53.5) < 0.05 and hypot(x0, y0, x1, y1) > 5:
                    # move endpoints to 55.52
                    t.SetStart(V(x0, 55.52))
                    t.SetEnd(V(x1, 55.52))
                    t.SetWidth(mm(1.20))
                elif abs(x0 - 122.8) < 0.05 and abs(x1 - 122.8) < 0.05:
                    # extend vertical to new y
                    ys, ye = sorted([y0, y1])
                    if ys < 54 < ye:
                        if abs(y0 - 53.5) < 0.05:
                            t.SetStart(V(x0, 55.52))
                        if abs(y1 - 53.5) < 0.05:
                            t.SetEnd(V(x1, 55.52))

        if keep("sh1_vhf_soft", mut_soft)[0]:
            kept.append("SH1 VHF soft shift y=55.52")

    # 2) RF_OUT variants
    rf_ok = False
    for name, mut in route_rf_out_variants():
        if keep(name, mut)[0]:
            kept.append(f"RF_OUT {name}")
            rf_ok = True
            break
    if not rf_ok:
        log("  RF_OUT all variants shorted — leave unconnected")

    # 3) Remaining priority stubs
    def mut_band(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        n = "BAND_SEL"
        u5 = (105.32, 108.368)
        u8 = (133.75, 62.312)
        u7 = (128.25, 55.688)
        j2 = (37.62, 92.17)
        v1 = (103.2, 108.37)
        v2 = (133.75, 64.20)
        v3 = (128.25, 57.20)
        add_track(b, n, fcu, u5[0], u5[1], v1[0], u5[1], W_SIG)
        add_via(b, n, *v1)
        add_track(b, n, in3, v1[0], v1[1], v1[0], 78.5, W_SIG)
        add_track(b, n, in3, v1[0], 78.5, v2[0], 78.5, W_SIG)
        add_track(b, n, in3, v2[0], 78.5, v2[0], v2[1], W_SIG)
        add_via(b, n, *v2)
        add_track(b, n, fcu, v2[0], v2[1], u8[0], u8[1], W_SIG)
        add_track(b, n, in3, v2[0], v2[1], v3[0], v2[1], W_SIG)
        add_track(b, n, in3, v3[0], v2[1], v3[0], v3[1], W_SIG)
        add_via(b, n, *v3)
        add_track(b, n, fcu, v3[0], v3[1], u7[0], u7[1], W_SIG)
        add_track(b, n, in3, v1[0], v1[1], j2[0], v1[1], W_SIG)
        add_track(b, n, in3, j2[0], v1[1], j2[0], j2[1], W_SIG)

    if keep("band", mut_band)[0]:
        kept.append("BAND_SEL")

    for tag, net, pts in [
        ("u1en1", "Net-(U1-V_{EN1})", [(97.57, 49.458), (97.57, 44.92), (97.84, 44.92)]),
        ("u1en1b", "Net-(U1-V_{EN1})", [(97.57, 49.458), (92.83, 49.458), (92.83, 64.92)]),
        ("u2en2", "Net-(U2-V_{EN2})", [(136.95, 102.218), (133.02, 102.218), (133.02, 108.0)]),
        ("u2en2b", "Net-(U2-V_{EN2})", [(133.02, 108.0), (133.02, 119.8), (130.01, 119.8)]),
        ("q3d", "Net-(Q3-D)", [(91.81, 64.92), (95.81, 64.92), (95.81, 41.92), (97.2575, 41.92)]),
        ("q2d", "Net-(Q2-D)", [(93.2575, 41.92), (92.83, 41.92), (92.83, 61.92)]),
        ("q1d", "Net-(Q1-D)", [(89.2575, 41.92), (89.2575, 50.17), (96.8575, 50.17)]),
        ("q1db", "Net-(Q1-D)", [(96.8575, 50.17), (87.81, 50.17), (87.81, 64.92)]),
        ("q6d", "Net-(Q6-D)", [(124.99, 119.8), (128.99, 119.8)]),
        ("q4d", "Net-(Q4-D)", [(122.4375, 97.0), (122.4375, 102.93), (120.99, 102.93), (120.99, 119.8)]),
        ("d1a", "Net-(D1-A)", [(149.01, 34.0), (150.51, 34.0), (150.51, 37.0)]),
        ("d1ab", "Net-(D1-A)", [(150.51, 37.0), (159.05, 37.0), (159.05, 31.5)]),
        ("d2a", "Net-(D2-A)", [(161.51, 38.0), (161.51, 48.0), (162.05, 48.0)]),
        ("d2ab", "Net-(D2-A)", [(161.51, 38.0), (136.0, 38.0), (136.0, 31.49)]),
    ]:
        if try_pts(tag, net, pts)[0]:
            kept.append(net)

    def mut_attd(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        n = "RF_ATT_DATA"
        u10 = (86.0625, 96.68)
        u11 = (93.0625, 96.68)
        j2 = (35.08, 59.15)
        add_track(b, n, fcu, u10[0], u10[1], u10[0], 95.5, W_SIG)
        add_track(b, n, fcu, u10[0], 95.5, u11[0], 95.5, W_SIG)
        add_track(b, n, fcu, u11[0], 95.5, u11[0], u11[1], W_SIG)
        v = (84.0, 95.5)
        add_track(b, n, fcu, u10[0], 95.5, v[0], v[1], W_SIG)
        add_via(b, n, *v)
        add_track(b, n, in3, v[0], v[1], j2[0], v[1], W_SIG)
        add_track(b, n, in3, j2[0], v[1], j2[0], j2[1], W_SIG)

    if keep("attd", mut_attd)[0]:
        kept.append("RF_ATT_DATA")

    def mut_mosi(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        n = "SPI_MOSI"
        r32 = (81.58, 112.68)
        u9 = (152.15, 69.0)
        j2 = (35.08, 115.03)
        v1 = (81.58, 114.0)
        v2 = (152.15, 70.5)
        add_track(b, n, fcu, r32[0], r32[1], v1[0], v1[1], W_SIG)
        add_via(b, n, *v1)
        add_track(b, n, in3, v1[0], v1[1], j2[0], v1[1], W_SIG)
        add_track(b, n, in3, j2[0], v1[1], j2[0], j2[1], W_SIG)
        add_track(b, n, in3, v1[0], v1[1], v2[0], v1[1], W_SIG)
        add_track(b, n, in3, v2[0], v1[1], v2[0], v2[1], W_SIG)
        add_via(b, n, *v2)
        add_track(b, n, fcu, v2[0], v2[1], u9[0], u9[1], W_SIG)

    if keep("mosi", mut_mosi)[0]:
        kept.append("SPI_MOSI")

    if try_pts("+1v8", "+1V8", [(40.375, 110.6), (42.2, 110.6)], 0.40)[0]:
        kept.append("+1V8 FB6")

    def mut_1v8_j2(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        n = "+1V8"
        fb = (40.375, 110.6)
        j2 = (32.54, 107.41)
        v = (40.375, 108.5)
        add_track(b, n, fcu, fb[0], fb[1], v[0], v[1], 0.40)
        add_via(b, n, *v)
        add_track(b, n, in3, v[0], v[1], j2[0], v[1], 0.40)
        add_track(b, n, in3, j2[0], v[1], j2[0], j2[1], 0.40)

    if keep("1v8_j2", mut_1v8_j2)[0]:
        kept.append("+1V8 J2")

    if try_pts("patemp", "PA_TEMP_VHF", [(147.99, 103.5), (150.5, 103.5), (150.5, 103.02)])[0]:
        kept.append("PA_TEMP_VHF local")

    def mut_patemp(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        n = "PA_TEMP_VHF"
        th = (147.99, 103.5)
        v = (147.99, 101.5)
        add_track(b, n, fcu, th[0], th[1], v[0], v[1], W_SIG)
        add_via(b, n, *v)
        add_track(b, n, in3, v[0], v[1], 135.5, v[1], W_SIG)
        add_track(b, n, in3, 135.5, v[1], 135.5, 62.8, W_SIG)

    if keep("patemp_in3", mut_patemp)[0]:
        kept.append("PA_TEMP_VHF In3")

    for tag, pts in [
        ("5v_r8", [(124.99, 116.8), (129.16, 116.8), (129.16, 115.0)]),
        ("5v_c19", [(133.98, 111.5), (136.08, 111.5), (136.08, 113.28)]),
        ("5v_c23", [(132.45, 115.0), (134.025, 115.0), (134.025, 116.0)]),
    ]:
        if try_pts(tag, "+5V", pts, W_HP)[0]:
            kept.append(f"+5V {tag}")

    if try_pts("r11", "Net-(R11-Pad2)", [(141.51, 31.5), (145.49, 31.5)])[0]:
        kept.append("R11-R13")
    if try_pts("c35", "Net-(C35-Pad1)", [(144.01, 31.5), (146.51, 31.5)])[0]:
        kept.append("C35 R12-R13")
    if try_pts("jp1", "Net-(JP1-B)", [(50.65, 90.5), (52.475, 90.5), (52.475, 94.365)])[0]:
        kept.append("JP1-B")

    # Widen remaining RF trunks one net at a time
    for net, target in [
        ("VHF", 1.20),
        ("UHF", 1.20),
        ("VHF/UHF-OUT", 1.20),
        ("RF_IN", 1.20),
        ("RF-antenna", 1.20),
        ("RF2", 1.20),
    ]:

        def mut(b, net=net, target=target):
            for t in b.GetTracks():
                if t.Type() == pcbnew.PCB_VIA_T:
                    continue
                if t.GetNetname() != net:
                    continue
                if b.GetLayerName(t.GetLayer()) != "F.Cu":
                    continue
                x0, y0 = to_mm(t.GetStart().x), to_mm(t.GetStart().y)
                x1, y1 = to_mm(t.GetEnd().x), to_mm(t.GetEnd().y)
                if hypot(x0, y0, x1, y1) <= 1.5:
                    continue
                if to_mm(t.GetWidth()) + 0.01 >= target:
                    continue
                # skip if inside U* courtyard region roughly — still widen trunks
                t.SetWidth(mm(target))

        if keep(f"w_{net}", mut)[0]:
            kept.append(f"widen {net}")

    df, cf = drc("final", refill=True)
    assert cf.get("shorting_items", 0) == 0
    assert cf.get("courtyards_overlap", 0) == 0
    by = unconnected_by_net(df)
    plots = plot_cans()
    all_kept, sig = update_notes(c0, cf, kept, by, prev_kept)
    report = {
        "baseline": dict(c0),
        "final": dict(cf),
        "kept": all_kept,
        "new_kept": kept,
        "sig": sig,
        "gnd": by.get("GND", 0),
        "p3v3": by.get("+3V3", 0),
        "plots": plots,
    }
    (WORK / "report.json").write_text(json.dumps(report, indent=2))
    log(
        "FINAL",
        {
            k: cf.get(k, 0)
            for k in (
                "shorting_items",
                "unconnected_items",
                "courtyards_overlap",
                "clearance",
                "track_width",
                "solder_mask_bridge",
                "tracks_crossing",
            )
        },
    )
    log("new_kept", kept)
    for n, c in sig[:30]:
        log(f"  {c:4d}  {n}")
    log("COMMIT_READY")


if __name__ == "__main__":
    main()
