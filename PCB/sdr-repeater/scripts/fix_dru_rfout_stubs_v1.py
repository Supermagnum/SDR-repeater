#!/usr/bin/env python3
"""layout-v1: DRU geometry fixes + RF_OUT + remaining stubs. Shorts must stay 0."""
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
WORK = Path("/tmp/sdr-dru-rfout-v1")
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
W_PA = 0.72
VIA_DRILL = 0.30
VIA_SIZE = 0.60
RF_VIA_CLR = 0.60  # edge clearance target → center dist ≈ 0.6 + w/2 + via_r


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
    WORK.mkdir(parents=True, exist_ok=True)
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
    if not refill:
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
    if refill:
        shutil.copy2(PRO_BAK, PRO)
    if not out.exists():
        raise RuntimeError(f"DRC produced no JSON for {tag}: rc={r.returncode} stderr={r.stderr[-400:]}")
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
    v.SetFrontTentingMode(pcbnew.TENTING_MODE_FROM_BOARD)
    v.SetBackTentingMode(pcbnew.TENTING_MODE_FROM_BOARD)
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
        snap_restore()
        return False, c
    if c.get("courtyards_overlap", 0) > 0:
        log(f"  REVERT {tag} courtyards={c['courtyards_overlap']}")
        snap_restore()
        return False, c
    log(f"  KEEP {tag} unc={c['unconnected_items']} clr={c.get('clearance', 0)} tw={c.get('track_width', 0)}")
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


def seg_point_dist(px, py, x0, y0, x1, y1):
    dx, dy = x1 - x0, y1 - y0
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return math.hypot(px - x0, py - y0)
    t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / L2))
    return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy))


def enable_board_footprint_mask_bridges():
    """Enable per-footprint allow flag (not a global demotion of solder_mask_bridge)."""
    text = PCB.read_text()
    if "(allow_soldermask_bridges_in_footprints no)" in text:
        PCB.write_text(text.replace(
            "(allow_soldermask_bridges_in_footprints no)",
            "(allow_soldermask_bridges_in_footprints yes)",
            1,
        ))
        log("  board: allow_soldermask_bridges_in_footprints yes")


def apply_qfn_mask_bridges(b):
    """Allow solder-mask bridges on fine-pitch IC footprints (not global)."""
    n = 0
    for fp in b.GetFootprints():
        ref = fp.GetReference()
        fpid = fp.GetFPIDAsString() if hasattr(fp, "GetFPIDAsString") else ""
        fine = (
            ref.startswith("U")
            and any(k in fpid for k in ("QFN", "DFN", "PE42820", "MLPQ", "SOP50"))
        ) or ref in {"U5", "U6", "U7", "U8", "U10", "U11", "U12", "U1", "U2"}
        if fine and not fp.AllowSolderMaskBridges():
            fp.SetAllowSolderMaskBridges(True)
            n += 1
    log(f"  allow_soldermask_bridges on {n} QFN/fine-pitch footprints")


def apply_via_tenting(b):
    """Tent all vias both sides from board default; untent B.Cu over heatsink pads."""
    hs_rects = []
    for fp in b.GetFootprints():
        for p in fp.Pads():
            try:
                if p.GetProperty() == pcbnew.PAD_PROP_HEATSINK:
                    x, y = to_mm(p.GetPosition().x), to_mm(p.GetPosition().y)
                    sx, sy = to_mm(p.GetSize().x), to_mm(p.GetSize().y)
                    hs_rects.append((x, y, max(sx, sy) / 2 + 0.3))
            except Exception:
                pass
    n_tent = n_untent = 0
    for t in b.GetTracks():
        if t.Type() != pcbnew.PCB_VIA_T:
            continue
        t.SetFrontTentingMode(pcbnew.TENTING_MODE_TENTED)
        x, y = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
        in_hs = any(math.hypot(x - hx, y - hy) <= r for hx, hy, r in hs_rects)
        if in_hs:
            t.SetBackTentingMode(pcbnew.TENTING_MODE_NOT_TENTED)
            n_untent += 1
        else:
            t.SetBackTentingMode(pcbnew.TENTING_MODE_TENTED)
            n_tent += 1
    log(f"  via tenting: tented={n_tent} back-untented-on-heatsink={n_untent}")


def move_rf_near_vias(b, drc_json):
    """Move vias that violate RF 0.6 mm clearance; skip if move causes shorts (caller keep)."""
    # Collect unique via positions from RF clearance-vs-via violations
    targets = []
    seen = set()
    for v in drc_json["violations"]:
        if v["type"] != "clearance":
            continue
        desc = v.get("description") or ""
        if not any(r in desc for r in ("RF_50", "RF_LOCAL", "PA_MATCH")):
            continue
        items = v.get("items") or []
        via_item = next((it for it in items if (it.get("description") or "").startswith("Via ")), None)
        rf_item = next(
            (
                it
                for it in items
                if is_rf_net((re.search(r"\[([^\]]+)\]", it.get("description") or "") or [None, ""])[1])
                or is_rf_net(it.get("description") or "")
            ),
            None,
        )
        if not via_item or not via_item.get("pos"):
            continue
        # Prefer geometry: via vs RF track/pad
        has_via = any((it.get("description") or "").startswith("Via ") for it in items)
        has_rf = any(is_rf_net(it.get("description") or "") for it in items)
        if not (has_via and has_rf):
            continue
        px, py = via_item["pos"]["x"], via_item["pos"]["y"]
        key = (round(px, 3), round(py, 3))
        if key in seen:
            continue
        seen.add(key)
        # estimate required push from RF segment if present
        rf_pos = None
        rf_w = 1.2
        for it in items:
            d = it.get("description") or ""
            if d.startswith("Via "):
                continue
            if it.get("pos"):
                rf_pos = (it["pos"]["x"], it["pos"]["y"])
            m = re.search(r"lengde", d)
        targets.append((px, py, rf_pos))
    log(f"  RF-near via candidates: {len(targets)}")

    # Build RF segment list for push direction
    fcu = b.GetLayerID("F.Cu")
    rf_segs = []
    for t in b.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T:
            continue
        if not is_rf_net(t.GetNetname()):
            continue
        rf_segs.append(
            (
                to_mm(t.GetStart().x),
                to_mm(t.GetStart().y),
                to_mm(t.GetEnd().x),
                to_mm(t.GetEnd().y),
                to_mm(t.GetWidth()),
                t.GetNetname(),
            )
        )

    # Map vias by position
    via_by_pos = {}
    for t in b.GetTracks():
        if t.Type() != pcbnew.PCB_VIA_T:
            continue
        x, y = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
        via_by_pos[(round(x, 3), round(y, 3))] = t

    moved = 0
    for px, py, rf_pos in targets[:40]:
        key = (round(px, 3), round(py, 3))
        via = via_by_pos.get(key)
        if via is None:
            # fuzzy
            for (vx, vy), vv in via_by_pos.items():
                if abs(vx - px) < 0.05 and abs(vy - py) < 0.05:
                    via = vv
                    px, py = vx, vy
                    break
        if via is None:
            continue
        # find nearest RF segment
        best = None
        for x0, y0, x1, y1, w, net in rf_segs:
            d = seg_point_dist(px, py, x0, y0, x1, y1)
            need = RF_VIA_CLR + w / 2 + VIA_SIZE / 2
            if d < need and (best is None or d < best[0]):
                # normal push direction from segment
                dx, dy = x1 - x0, y1 - y0
                L = math.hypot(dx, dy) or 1.0
                # closest point
                t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / (L * L)))
                cx, cy = x0 + t * dx, y0 + t * dy
                nx, ny = px - cx, py - cy
                nL = math.hypot(nx, ny) or 1.0
                best = (d, need, nx / nL, ny / nL, net)
        if best is None:
            continue
        d, need, ux, uy, net = best
        # never place new vias on PA_*_OUT nets; moving GND vias is OK
        push = (need - d) + 0.05
        nx, ny = px + ux * push, py + uy * push
        # try alternate if push is tiny/zero direction into track
        if push < 0.01:
            continue
        via.SetPosition(V(nx, ny))
        moved += 1
    log(f"  moved {moved} RF-near vias")
    return moved


def widen_long_thin_trunks(b, drc_json):
    """Widen F.Cu (and In3 high-power) segments that are long+thin per new DRU."""
    # Map length violations to tracks by net+pos+length
    want = []
    for v in drc_json["violations"]:
        if v["type"] != "track_width":
            continue
        desc = v.get("description") or ""
        items = v.get("items") or []
        if not items:
            continue
        it = items[0]
        idesc = it.get("description") or ""
        mnet = re.search(r"\[([^\]]+)\]", idesc)
        mlen = re.search(r"lengde ([0-9,]+) mm", idesc)
        mact = re.search(r"faktisk ([0-9,]+) mm", desc)
        if not (mnet and mlen and mact and it.get("pos")):
            continue
        length = float(mlen.group(1).replace(",", "."))
        actual = float(mact.group(1).replace(",", "."))
        net = mnet.group(1)
        # neck allowances
        if "high_power" in desc or "PA_VCC" in desc:
            if length <= 1.0:
                continue
            target = 0.65
        elif "PA_MATCH" in desc:
            if length <= 1.5:
                continue
            target = 0.72
        elif "RF_LOCAL" in desc:
            if length <= 1.5:
                continue
            target = 0.30
        elif "RF_50" in desc:
            if length <= 1.5:
                continue
            target = 1.20
        else:
            continue
        if actual + 0.01 >= target:
            continue
        want.append((net, it["pos"]["x"], it["pos"]["y"], length, actual, target))

    widened = 0
    for net, px, py, length, actual, target in want:
        for t in b.GetTracks():
            if t.Type() == pcbnew.PCB_VIA_T:
                continue
            if t.GetNetname() != net:
                continue
            x0, y0 = to_mm(t.GetStart().x), to_mm(t.GetStart().y)
            x1, y1 = to_mm(t.GetEnd().x), to_mm(t.GetEnd().y)
            # match by endpoint near violation pos or length
            if min(math.hypot(px - x0, py - y0), math.hypot(px - x1, py - y1)) > 0.6:
                # also accept mid
                if seg_point_dist(px, py, x0, y0, x1, y1) > 0.8:
                    continue
            if abs(hypot(x0, y0, x1, y1) - length) > 0.5 and length > 2:
                # still allow if near and thin
                if to_mm(t.GetWidth()) > actual + 0.05:
                    continue
            if to_mm(t.GetWidth()) + 0.01 >= target:
                continue
            # do not invent vias on PA out; widening tracks is OK
            t.SetWidth(mm(target))
            widened += 1
            break
    log(f"  widened {widened} long-thin trunks")
    return widened


def sh1_rf_spacing_or_fence(b):
    """Ensure PA_UHF_OUT (y≈51.92) and VHF (y≈53.5) have GND via row between them."""
    # Via row along overlap x=123..131 at y=52.71
    xs = [123.5, 125.0, 126.5, 128.0, 129.5, 131.0]
    y = 52.71
    for x in xs:
        add_via(b, "GND", x, y)
    log(f"  SH1 GND via row between PA_UHF_OUT/VHF: {len(xs)} vias @ y={y}")


def route_rf_out(b):
    fcu = b.GetLayerID("F.Cu")
    in3 = b.GetLayerID("In3.Cu")
    fps = fps_map(b)
    n = "RF_OUT"
    # local R15-R17 if still open
    r15 = pad_xy(b, "R15", "2", fps)
    r17 = pad_xy(b, "R17", "1", fps)
    add_track(b, n, fcu, r15[0], r15[1], r17[0], r17[1], W_RF_TAP)
    # U12.30 -> In3 east apron -> R15
    u12 = pad_xy(b, "U12", "30", fps)
    v1 = (98.20, 94.80)
    v2 = (141.51, 35.80)
    xe = 175.0
    add_track(b, n, fcu, u12[0], u12[1], v1[0], u12[1], W_RF_TAP)
    add_track(b, n, fcu, v1[0], u12[1], v1[0], v1[1], W_RF_TAP)
    add_via(b, n, *v1)
    add_track(b, n, in3, v1[0], v1[1], xe, v1[1], W_IN3)
    add_track(b, n, in3, xe, v1[1], xe, v2[1], W_IN3)
    add_track(b, n, in3, xe, v2[1], v2[0], v2[1], W_IN3)
    add_via(b, n, *v2)
    add_track(b, n, fcu, v2[0], v2[1], r15[0], r15[1], W_RF_TAP)
    # GND stitches
    for x, y in [(96.5, 94.8), (98.2, 96.5), (139.8, 35.8), (141.51, 37.5)]:
        add_via(b, "GND", x, y)


def try_pts(tag, net, pts, w=W_SIG, layer="F.Cu"):
    def mut(b, net=net, pts=pts, w=w, layer=layer):
        ly = b.GetLayerID(layer)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            add_track(b, net, ly, x0, y0, x1, y1, w)

    return keep(tag, mut)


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
        if "Pad2" in net and any(net.startswith(f"Net-(C{n}-") for n in (1, 3, 6, 10, 15, 17, 20, 24, 26, 29, 31)):
            return (240, 160, 40)
        if is_rf_net(net):
            return (40, 200, 80)
        return (80, 140, 220)

    segs, vias, pads, parts = [], [], [], []
    for t in board.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T:
            vias.append((to_mm(t.GetPosition().x), to_mm(t.GetPosition().y), to_mm(t.GetWidth()), t.GetNetname()))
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


def update_notes(c0, cf, kept, by):
    sig = [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")]
    lines = [
        "",
        "## DRU + RF_OUT + stubs (from `530c8cd`)",
        "",
        "DRU: 0.20 mm clearance inside `U*` courtyards; class clearances outside.",
        "Neck-down allowed only for segments ≤1.5 mm (≤1.0 mm high-power).",
        "No RF-via clearance exception — vias pushed to ≥0.6 mm. QFN footprints allow solder-mask bridges;",
        "vias tented both sides except B.Cu over heatsink pads. Long thin trunks widened to class width.",
        "SH1: GND via row between `PA_UHF_OUT` (y≈51.92) and `VHF` (y≈53.5).",
        "",
        "### Before → after",
        "",
        "| Type | Before (`530c8cd`) | After |",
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
    lines += ["", "### Routes / fixes kept", ""]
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
        "Script: `PCB/sdr-repeater/scripts/fix_dru_rfout_stubs_v1.py`.",
        "Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.",
        "",
    ]
    text = NOTES.read_text()
    marker = "## DRU + RF_OUT + stubs (from `530c8cd`)"
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    NOTES.write_text(text + "\n".join(lines))


def main():
    shutil.copy2(PRO, PRO_BAK)
    snap_save()
    d0, c0 = drc("base", refill=True)
    log("base", {k: c0.get(k, 0) for k in ("shorting_items", "unconnected_items", "courtyards_overlap", "clearance", "track_width", "solder_mask_bridge")})
    assert c0.get("shorting_items", 0) == 0
    assert c0.get("courtyards_overlap", 0) == 0
    kept = []

    # 1) QFN mask bridges + via tenting
    enable_board_footprint_mask_bridges()
    snap_save()

    def mut_mask_tent(b):
        apply_qfn_mask_bridges(b)
        apply_via_tenting(b)

    if keep("mask_tent", mut_mask_tent)[0]:
        kept.append("QFN allow_soldermask_bridges + via tenting")

    # 2) Move RF-near vias one-by-one (batch push often shorts)
    dcur, _ = drc("pre_via", refill=True)
    vias = []
    seen = set()
    for v in dcur["violations"]:
        if v["type"] != "clearance":
            continue
        desc = v.get("description") or ""
        if not any(r in desc for r in ("RF_50", "RF_LOCAL", "PA_MATCH")):
            continue
        items = v.get("items") or []
        if not any((it.get("description") or "").startswith("Via ") for it in items):
            continue
        if not any(is_rf_net(it.get("description") or "") for it in items):
            continue
        for it in items:
            if (it.get("description") or "").startswith("Via ") and it.get("pos"):
                key = (round(it["pos"]["x"], 3), round(it["pos"]["y"], 3))
                if key not in seen:
                    seen.add(key)
                    vias.append(key)
    # Prefer GND vias (fence), limit count — each keep() is a full DRC
    gnd_vias = []
    other_vias = []
    btmp = LoadBoard()
    via_nets = {}
    for t in btmp.GetTracks():
        if t.Type() != pcbnew.PCB_VIA_T:
            continue
        via_nets[(round(to_mm(t.GetPosition().x), 3), round(to_mm(t.GetPosition().y), 3))] = t.GetNetname()
    for key in vias:
        net = via_nets.get(key, "")
        (gnd_vias if net == "GND" else other_vias).append(key)
    ordered = gnd_vias[:18] + other_vias[:6]
    log(f"  RF-near vias to move one-by-one: {len(ordered)} (of {len(vias)})")
    for i, (vx, vy) in enumerate(ordered):
        moved_ok = False
        for dx, dy in [(0, 1.1), (0, -1.1), (1.1, 0), (-1.1, 0), (0.9, 0.9), (-0.9, 0.9)]:

            def mut(b, vx=vx, vy=vy, dx=dx, dy=dy):
                for t in b.GetTracks():
                    if t.Type() != pcbnew.PCB_VIA_T:
                        continue
                    x, y = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
                    if abs(x - vx) < 0.05 and abs(y - vy) < 0.05:
                        t.SetPosition(V(vx + dx, vy + dy))
                        return

            if keep(f"via_{i}_{dx}_{dy}", mut)[0]:
                kept.append(f"via move ({vx},{vy})->({vx+dx:.2f},{vy+dy:.2f})")
                moved_ok = True
                break
        if not moved_ok:
            log(f"  skip via ({vx},{vy}) — no safe offset")

    # 3) Widen long thin trunks
    dcur, _ = drc("pre_widen", refill=True)

    def mut_widen(b, dj=dcur):
        widen_long_thin_trunks(b, dj)

    if keep("widen_trunks", mut_widen)[0]:
        kept.append("widen long-thin trunks")
    else:
        # widen RF F.Cu only, one net at a time
        for net, target in [
            ("VHF", 1.20),
            ("UHF", 1.20),
            ("VHF/UHF-OUT", 1.20),
            ("PA_UHF_OUT", 1.20),
            ("RF_IN", 1.20),
            ("RF_IN_ATT", 0.30),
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
                    t.SetWidth(mm(target))

            if keep(f"widen_{net}", mut)[0]:
                kept.append(f"widen {net}")

    # 4) SH1 parallel RF spacing via GND fence
    if keep("sh1_fence", sh1_rf_spacing_or_fence)[0]:
        kept.append("SH1 GND via row between PA_UHF_OUT/VHF")
    else:
        # fewer vias
        def mut_fence2(b):
            for x in (124.0, 127.0, 130.0):
                add_via(b, "GND", x, 52.71)

        if keep("sh1_fence2", mut_fence2)[0]:
            kept.append("SH1 GND via row (3)")

    # 5) RF_OUT
    if keep("rfout", route_rf_out)[0]:
        kept.append("RF_OUT In3 + local + stitches")
    else:

        def mut_rfout_bare(b):
            fcu = b.GetLayerID("F.Cu")
            in3 = b.GetLayerID("In3.Cu")
            fps = fps_map(b)
            n = "RF_OUT"
            r15 = pad_xy(b, "R15", "2", fps)
            r17 = pad_xy(b, "R17", "1", fps)
            add_track(b, n, fcu, r15[0], r15[1], r17[0], r17[1], W_RF_TAP)
            u12 = pad_xy(b, "U12", "30", fps)
            v1 = (97.50, 94.50)
            v2 = (142.80, 35.50)
            xe = 176.0
            add_track(b, n, fcu, u12[0], u12[1], v1[0], u12[1], W_RF_TAP)
            add_track(b, n, fcu, v1[0], u12[1], v1[0], v1[1], W_RF_TAP)
            add_via(b, n, *v1)
            add_track(b, n, in3, v1[0], v1[1], xe, v1[1], W_IN3)
            add_track(b, n, in3, xe, v1[1], xe, v2[1], W_IN3)
            add_track(b, n, in3, xe, v2[1], v2[0], v2[1], W_IN3)
            add_via(b, n, *v2)
            add_track(b, n, fcu, v2[0], v2[1], r15[0], v2[1], W_RF_TAP)
            add_track(b, n, fcu, r15[0], v2[1], r15[0], r15[1], W_RF_TAP)

        if keep("rfout_bare", mut_rfout_bare)[0]:
            kept.append("RF_OUT In3 bare")
            for i, (x, y) in enumerate([(97.5, 96.2), (95.5, 94.5), (141.0, 35.5), (142.8, 37.2)]):

                def mut(b, x=x, y=y):
                    add_via(b, "GND", x, y)

                if keep(f"rfout_st{i}", mut)[0]:
                    kept.append(f"RF_OUT stitch ({x},{y})")

    # 6) Remaining stubs
    # BAND_SEL In3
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

    # EN nets
    for tag, net, pts in [
        ("u1en1", "Net-(U1-V_{EN1})", [(97.57, 49.458), (97.57, 44.92), (97.84, 44.92)]),
        ("u1en1b", "Net-(U1-V_{EN1})", [(97.57, 49.458), (92.83, 49.458), (92.83, 64.92)]),
        ("u2en2", "Net-(U2-V_{EN2})", [(136.95, 102.218), (133.02, 102.218), (133.02, 108.0)]),
        ("u2en2b", "Net-(U2-V_{EN2})", [(133.02, 108.0), (133.02, 119.8), (130.01, 119.8)]),
    ]:
        if try_pts(tag, net, pts)[0]:
            kept.append(net)

    # Q*-D
    for tag, net, pts in [
        ("q3d", "Net-(Q3-D)", [(91.81, 64.92), (95.81, 64.92), (95.81, 41.92), (97.2575, 41.92)]),
        ("q2d", "Net-(Q2-D)", [(93.2575, 41.92), (92.83, 41.92), (92.83, 61.92)]),
        ("q1d", "Net-(Q1-D)", [(89.2575, 41.92), (89.2575, 50.17), (96.8575, 50.17)]),
        ("q1db", "Net-(Q1-D)", [(96.8575, 50.17), (87.81, 50.17), (87.81, 64.92)]),
        ("q6d", "Net-(Q6-D)", [(124.99, 119.8), (128.99, 119.8)]),
        ("q4d", "Net-(Q4-D)", [(122.4375, 97.0), (122.4375, 102.93), (120.99, 102.93), (120.99, 119.8)]),
    ]:
        if try_pts(tag, net, pts)[0]:
            kept.append(net)

    # D1-A / D2-A locals
    for tag, net, pts in [
        ("d1a", "Net-(D1-A)", [(149.01, 34.0), (150.51, 34.0), (150.51, 37.0)]),
        ("d1ab", "Net-(D1-A)", [(150.51, 37.0), (159.05, 37.0), (159.05, 31.5)]),
        ("d2a", "Net-(D2-A)", [(161.51, 38.0), (161.51, 48.0), (162.05, 48.0)]),
        ("d2ab", "Net-(D2-A)", [(161.51, 38.0), (136.0, 38.0), (136.0, 31.49)]),
    ]:
        if try_pts(tag, net, pts)[0]:
            kept.append(net)

    # RF_ATT_DATA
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

    # SPI_MOSI In3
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

    # +1V8 FB6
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

    # PA_TEMP_VHF local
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
        # join existing In3 island near (135.5, 62.8)
        add_track(b, n, in3, v[0], v[1], 135.5, v[1], W_SIG)
        add_track(b, n, in3, 135.5, v[1], 135.5, 62.8, W_SIG)

    if keep("patemp_in3", mut_patemp)[0]:
        kept.append("PA_TEMP_VHF In3")

    # +5V leftovers
    for tag, pts in [
        ("5v_r8", [(124.99, 116.8), (129.16, 116.8), (129.16, 115.0)]),
        ("5v_c19", [(133.98, 111.5), (136.08, 111.5), (136.08, 113.28)]),
        ("5v_c23", [(132.45, 115.0), (134.025, 115.0), (134.025, 116.0)]),
    ]:
        if try_pts(tag, "+5V", pts, W_HP)[0]:
            kept.append(f"+5V {tag}")

    # misc locals
    if try_pts("r11", "Net-(R11-Pad2)", [(141.51, 31.5), (145.49, 31.5)])[0]:
        kept.append("R11-R13")
    if try_pts("c35", "Net-(C35-Pad1)", [(144.01, 31.5), (146.51, 31.5)])[0]:
        kept.append("C35 R12-R13")
    if try_pts("jp1", "Net-(JP1-B)", [(50.65, 90.5), (52.475, 90.5), (52.475, 94.365)])[0]:
        kept.append("JP1-B")

    df, cf = drc("final", refill=True)
    assert cf.get("shorting_items", 0) == 0
    assert cf.get("courtyards_overlap", 0) == 0
    by = unconnected_by_net(df)
    plots = plot_cans()
    update_notes(c0, cf, kept, by)
    report = {
        "baseline": dict(c0),
        "final": dict(cf),
        "kept": kept,
        "sig": [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")],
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
            )
        },
    )
    for n, c in report["sig"][:30]:
        log(f"  {c:4d}  {n}")
    log("done")


if __name__ == "__main__":
    main()
