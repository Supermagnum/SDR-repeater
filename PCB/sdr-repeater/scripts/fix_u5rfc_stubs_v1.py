#!/usr/bin/env python3
"""layout-v1: route Net-(U5-RFC) + remaining stubs. Shorts must stay 0."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

os.environ.setdefault("WX_LOG_LEVEL", "0")
import pcbnew

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
PRO = ROOT / "sdr-repeater.kicad_pro"
REPO = ROOT.parents[1]
WORK = Path("/tmp/sdr-u5rfc-stubs-v1")
WORK.mkdir(parents=True, exist_ok=True)
PRO_BAK = WORK / "pro.bak"
SNAP = WORK / "snap.kicad_pcb"
IMG = REPO / "docs" / "img" / "layout"
NOTES = REPO / "docs" / "layout-notes.md"
CANS = {"SH1": (141.07, 51.92), "SH2": (94.32, 51.92), "SH3": (95.07, 104.68), "SH4": (141.20, 104.68)}
HALF = 22.185

W_RF = 1.20
W_RF_TAP = 0.40
W_IN3_RF = 0.21  # PA_UHF_IN stripline
W_HP = 0.65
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
    """Mutate, refill zones, keep only if shorts stay 0 (pcbnew save can invalidate unfilled DRC)."""
    snap_save()
    b = LoadBoard()
    mut(b)
    save(b)
    d2, c2 = drc(tag, refill=True)
    if c2.get("shorting_items", 0) > 0:
        log(f"  REVERT {tag} shorts={c2['shorting_items']}")
        for v in d2["violations"]:
            if v["type"] == "shorting_items":
                log("   ", [it.get("description") for it in v["items"][:3]])
        snap_restore()
        return False, c2
    log(f"  KEEP {tag} unc={c2['unconnected_items']} clr={c2.get('clearance', 0)}")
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


def item_kind(desc: str) -> str:
    d = desc or ""
    if d.startswith("Pad ") or "PTH-pad" in d:
        if "QFN" in d or re.search(r"av U\d+", d):
            return "QFN/IC pad"
        if re.search(r"av (C|R|L|FB|TH|D|Q)\d+", d):
            return "passive/discrete pad"
        if "av J" in d or "PTH-pad" in d:
            return "connector pad"
        return "pad"
    if d.startswith("Via "):
        return "via"
    if d.startswith("Spor "):
        return "track"
    if "Mask" in d or "loddemaske" in d.lower() or "Rektangel" in d:
        return "mask aperture"
    return "other"


def classify_violations(drc_json):
    """Group clearance / solder_mask_bridge / track_width by rule + location type."""
    rows = []
    for typ in ("clearance", "solder_mask_bridge", "track_width"):
        buckets = Counter()
        proposed = {}
        for v in drc_json["violations"]:
            if v["type"] != typ:
                continue
            desc = v.get("description") or ""
            rule_m = re.search(r"regel '([^']+)'", desc)
            rule = rule_m.group(1) if rule_m else typ
            items = v.get("items") or []
            kinds = [item_kind(it.get("description", "")) for it in items]
            # location heuristic
            blob = " ".join(it.get("description", "") for it in items)
            if typ == "track_width":
                len_m = re.search(r"lengde ([0-9,]+) mm", blob)
                length = float(len_m.group(1).replace(",", ".")) if len_m else None
                act_m = re.search(r"faktisk ([0-9,]+) mm", desc)
                actual = float(act_m.group(1).replace(",", ".")) if act_m else None
                if length is not None and length <= 3.0 and actual is not None and actual < 1.0:
                    loc = "neck-down at pad / short taper"
                elif "Pad " in blob:
                    loc = "track at pad entry"
                else:
                    loc = "long trunk below class width"
            elif typ == "solder_mask_bridge":
                if "Baksidelag" in desc or "B.Mask" in blob:
                    loc = "B.Mask via/pad bridge"
                elif any(k == "QFN/IC pad" for k in kinds):
                    loc = "F.Mask QFN pitch bridge"
                elif any(k == "passive/discrete pad" for k in kinds):
                    loc = "F.Mask discrete pad bridge"
                else:
                    loc = "F.Mask general bridge"
            else:  # clearance
                if "QFN/IC pad" in kinds and ("track" in kinds or "via" in kinds or "pad" in kinds):
                    loc = "RF/HP clearance on QFN pins"
                elif "passive/discrete pad" in kinds:
                    loc = "RF/HP clearance vs discrete pad"
                elif kinds.count("via") >= 1 and "track" in kinds:
                    loc = "RF clearance vs GND/power via"
                elif "track" in kinds and "track" == kinds[0] and kinds.count("track") >= 2:
                    loc = "track-track clearance"
                elif "inside" in desc.lower():
                    loc = "inside footprint"
                else:
                    loc = "general copper clearance"
            key = (typ, rule, loc)
            buckets[key] += 1
            if key not in proposed:
                if typ == "clearance" and "RF_50" in rule:
                    proposed[key] = (
                        "Add pad-local exception: RF_50/_LONG clearance 0.30 mm within 1.0 mm of "
                        "same-footprint pads / allow neck clearance; keep 0.60 mm on open coplanar."
                    )
                elif typ == "clearance" and "high_power" in rule:
                    proposed[key] = (
                        "Relax high-power clearance to 0.35 mm at QFN/0402 pitch, keep 0.60 mm "
                        "on long trunks / zone edges."
                    )
                elif typ == "clearance" and "PA_MATCH" in rule:
                    proposed[key] = "PA_MATCH local clearance 0.30 mm at PA pin fanout; 0.60 mm elsewhere."
                elif typ == "track_width" and "RF_50" in rule:
                    proposed[key] = (
                        "RF_50/_LONG: allow min 0.25–0.40 mm for ≤3 mm pad neck-downs; require "
                        "1.20 mm only for runs >3 mm (or move long necks to RF_LOCAL class)."
                    )
                elif typ == "track_width" and "high_power" in rule:
                    proposed[key] = (
                        "high-power: allow 0.25–0.40 mm neck ≤2 mm into vias/pads; keep 0.65 mm opt on trunks."
                    )
                elif typ == "track_width" and "RF_LOCAL" in rule:
                    proposed[key] = "RF_LOCAL min width 0.20 mm to match 0402 fanout (opt stay 0.30)."
                elif typ == "solder_mask_bridge":
                    proposed[key] = (
                        "Do not treat solder_mask_bridge as hard error for ≤0.5 mm QFN pitch / "
                        "via tents; or increase mask expansion only on RF trunks (not pad-local)."
                    )
                else:
                    proposed[key] = "Review rule threshold vs local geometry; prefer location-scoped DRU exception."
        for key, cnt in sorted(buckets.items(), key=lambda kv: (-kv[1], kv[0])):
            rows.append(
                {
                    "type": key[0],
                    "rule": key[1],
                    "location": key[2],
                    "count": cnt,
                    "proposed_dru": proposed[key],
                }
            )
    return rows


def add_gnd_stitches(b, cx, cy, offsets):
    for dx, dy in offsets:
        add_via(b, "GND", cx + dx, cy + dy)


def route_u5_rfc_in3(b):
    """F stub → In3 0.21 mm at x=172 east apron → F stub to R16 (path E)."""
    fcu = b.GetLayerID("F.Cu")
    in3 = b.GetLayerID("In3.Cu")
    fps = fps_map(b)
    n = "Net-(U5-RFC)"
    u5 = pad_xy(b, "U5", "28", fps)
    r16 = pad_xy(b, "R16", "2", fps)
    # exit south of U5.28; enter at y=35 clear of SH1 fence vias near y=36.5–39
    v1 = (105.32, 115.50)
    v2 = (144.01, 35.00)
    x_east = 172.00
    add_track(b, n, fcu, u5[0], u5[1], v1[0], v1[1], W_RF_TAP)
    add_via(b, n, v1[0], v1[1])
    add_track(b, n, in3, v1[0], v1[1], x_east, v1[1], W_IN3_RF)
    add_track(b, n, in3, x_east, v1[1], x_east, v2[1], W_IN3_RF)
    add_track(b, n, in3, x_east, v2[1], v2[0], v2[1], W_IN3_RF)
    add_via(b, n, v2[0], v2[1])
    add_track(b, n, fcu, v2[0], v2[1], r16[0], r16[1], W_RF_TAP)


def route_u5_rfc_stitches():
    """Candidate GND stitches around path-E transitions (2–4 per end; keep-if-better)."""
    return [
        # near U5 exit via (105.32, 115.50)
        (103.50, 118.20),
        (105.32, 118.20),
        (103.20, 115.50),
        (107.50, 118.20),
        (101.50, 117.50),
        # near R16 entry via (144.01, 35.00)
        (142.00, 35.00),
        (140.50, 35.00),
        (142.00, 33.50),
        (144.01, 32.50),
        (146.50, 32.50),
        # near east corner transitions
        (170.00, 115.50),
        (172.00, 117.50),
        (170.00, 35.00),
        (172.00, 37.00),
    ]


def remove_fence_vias_box(b, xmin, xmax, ymin, ymax):
    """Remove GND vias in box (can fence blockers)."""
    doomed = []
    for t in b.GetTracks():
        if t.Type() != pcbnew.PCB_VIA_T:
            continue
        if t.GetNetname() != "GND":
            continue
        x, y = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
        if xmin <= x <= xmax and ymin <= y <= ymax:
            doomed.append(t)
    for t in doomed:
        b.Delete(t)
    return len(doomed)


def plot_cans():
    from PIL import Image, ImageDraw

    board = LoadBoard()
    fcu = board.GetLayerID("F.Cu")
    SCALE = 18
    MARGIN = 3.0
    BG = (18, 18, 22)
    CAN_OUTLINE = (180, 180, 100)

    def net_color(net):
        if not net:
            return (80, 80, 80)
        if net in ("GND",):
            return (60, 60, 60)
        if net.startswith("+") or net in ("VR_DIG", "VR_ANA1", "VR_ANA2", "VR_PA"):
            return (220, 60, 60)
        if "Pad2" in net and any(
            net.startswith(f"Net-(C{n}-") for n in (1, 3, 6, 10, 15, 17, 20, 24, 26, 29, 31)
        ):
            return (240, 160, 40)
        if any(k in net for k in ("RF", "VHF", "UHF", "PA_", "antenna", "Att", "RFC")):
            return (40, 200, 80)
        return (80, 140, 220)

    segs = []
    for t in board.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T:
            continue
        if t.GetLayer() != fcu:
            continue
        a, e = t.GetStart(), t.GetEnd()
        segs.append((to_mm(a.x), to_mm(a.y), to_mm(e.x), to_mm(e.y), to_mm(t.GetWidth()), t.GetNetname()))
    vias = []
    for t in board.GetTracks():
        if t.Type() != pcbnew.PCB_VIA_T:
            continue
        vias.append((to_mm(t.GetPosition().x), to_mm(t.GetPosition().y), to_mm(t.GetWidth()), t.GetNetname()))
    pads = []
    parts = []
    for fp in board.GetFootprints():
        bb = fp.GetBoundingBox(False, False)
        parts.append(
            (
                to_mm(bb.GetLeft()),
                to_mm(bb.GetTop()),
                to_mm(bb.GetRight()),
                to_mm(bb.GetBottom()),
                fp.GetReference(),
            )
        )
        for p in fp.Pads():
            pads.append(
                (
                    to_mm(p.GetPosition().x),
                    to_mm(p.GetPosition().y),
                    to_mm(p.GetSize().x),
                    to_mm(p.GetSize().y),
                    p.GetNetname(),
                    fp.GetReference(),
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
        img = Image.new("RGB", (W, H), BG)
        draw = ImageDraw.Draw(img)
        x0, y0 = mm_to_px(cx - HALF, cy - HALF, xmin, ymin)
        x1, y1 = mm_to_px(cx + HALF, cy + HALF, xmin, ymin)
        draw.rectangle([x0, y0, x1, y1], outline=CAN_OUTLINE, width=2)
        for l, t, r, bot, ref in parts:
            if not (in_box(l, t, xmin, xmax, ymin, ymax) or in_box(r, bot, xmin, xmax, ymin, ymax)):
                continue
            p0 = mm_to_px(l, t, xmin, ymin)
            p1 = mm_to_px(r, bot, xmin, ymin)
            draw.rectangle([p0, p1], outline=(70, 70, 90), width=1)
        for wx, wy, sx, sy, net, ref in pads:
            if not in_box(wx, wy, xmin, xmax, ymin, ymax):
                continue
            col = net_color(net)
            hw, hh = sx / 2 * SCALE, sy / 2 * SCALE
            px, py = mm_to_px(wx, wy, xmin, ymin)
            draw.rectangle([px - hw, py - hh, px + hw, py + hh], fill=col)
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
            col = net_color(net)
            width_px = max(1, int(w * SCALE))
            p0 = mm_to_px(x0s, y0s, xmin, ymin)
            p1 = mm_to_px(x1s, y1s, xmin, ymin)
            draw.line([p0, p1], fill=col, width=width_px)
        draw.text((8, 8), f"{name} F.Cu  center=({cx:.1f},{cy:.1f})", fill=(240, 240, 240))
        draw.text((8, 24), "green=RF  orange=PA_MATCH  blue=ctrl  red=pwr", fill=(160, 160, 160))
        out = IMG / f"can_{name}_FCu.png"
        img.save(out)
        written.append(str(out))
        log(f"  wrote {out}")
    return written


def update_notes(c0, cf, kept, by, class_rows, plots):
    sig = [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")]
    lines = [
        "",
        "## U5-RFC + stubs (from `91604ed`)",
        "",
        "Route `Net-(U5-RFC)` U5.p28 → R16 cluster (In3 stripline if F.Cu blocked, with GND stitches).",
        "Then remaining stubs (+5V, BAND_SEL, EN, RF_OUT, Q*-D, AIN, RF_ATT_DATA) and one-via-per-pad GND/+3V3.",
        "**Shorts must stay 0**. DRU changes proposed only (not applied).",
        "",
        "### Before → after",
        "",
        "| Type | Before (`91604ed`) | After |",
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
        "### Violation classification (no DRU applied)",
        "",
        "| Type | Rule | Location / cause | Count | Proposed DRU |",
        "|------|------|------------------|------:|--------------|",
    ]
    for r in class_rows:
        lines.append(
            f"| `{r['type']}` | `{r['rule']}` | {r['location']} | {r['count']} | {r['proposed_dru']} |"
        )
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
        "Script: `PCB/sdr-repeater/scripts/fix_u5rfc_stubs_v1.py`.",
        "Plots: `docs/img/layout/can_SH{1,2,3,4}_FCu.png`.",
        "",
    ]
    text = NOTES.read_text()
    marker = "## U5-RFC + stubs (from `91604ed`)"
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    NOTES.write_text(text + "\n".join(lines))


def try_track(tag, net, pts, w=W_SIG, layer_name="F.Cu"):
    def mut(b, net=net, pts=pts, w=w, layer_name=layer_name):
        layer = b.GetLayerID(layer_name)
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            add_track(b, net, layer, x0, y0, x1, y1, w)

    return keep(tag, mut)


def main():
    shutil.copy2(PRO, PRO_BAK)
    snap_save()
    d0, c0 = drc("base", refill=True)
    log("base", {k: c0.get(k, 0) for k in ("shorting_items", "unconnected_items", "courtyards_overlap", "clearance")})
    assert c0.get("shorting_items", 0) == 0
    assert c0.get("courtyards_overlap", 0) == 0
    kept = []

    # --- 1. Net-(U5-RFC) path E (In3 x=172), then GND stitches one-by-one ---
    ok, _ = keep("rfc_in3", route_u5_rfc_in3)
    if ok:
        kept.append("U5-RFC In3 east apron x=172")
        for i, (sx, sy) in enumerate(route_u5_rfc_stitches()):

            def mut_st(b, sx=sx, sy=sy):
                add_via(b, "GND", sx, sy)

            if keep(f"rfc_stitch_{i}", mut_st)[0]:
                kept.append(f"U5-RFC GND stitch ({sx:.2f},{sy:.2f})")
    else:
        log("ERROR: U5-RFC In3 path E failed — aborting RF trunk")
        raise SystemExit(2)

    # --- 2. Violation classification (fresh DRC, no DRU changes) ---
    d_cls, c_cls = drc("classify", refill=True)
    class_rows = classify_violations(d_cls)
    (WORK / "classification.json").write_text(json.dumps(class_rows, indent=2))
    log(f"classification rows: {len(class_rows)}")

    # --- 3. Remaining stubs ---
    # RF_OUT local R15-R17 then In3 long
    def mut_rfout_local(b):
        fcu = b.GetLayerID("F.Cu")
        fps = fps_map(b)
        n = "RF_OUT"
        r15 = pad_xy(b, "R15", "2", fps)
        r17 = pad_xy(b, "R17", "1", fps)
        add_track(b, n, fcu, r15[0], r15[1], r17[0], r17[1], W_RF_TAP)

    if keep("rfout_local", mut_rfout_local)[0]:
        kept.append("RF_OUT R15-R17")

    def mut_rfout_in3(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        fps = fps_map(b)
        n = "RF_OUT"
        u12 = pad_xy(b, "U12", "30", fps)
        r15 = pad_xy(b, "R15", "2", fps)
        v1 = (100.75, 95.50)
        v2 = (141.51, 36.50)
        add_track(b, n, fcu, u12[0], u12[1], v1[0], v1[1], W_RF_TAP)
        add_via(b, n, v1[0], v1[1])
        add_track(b, n, in3, v1[0], v1[1], 166.0, v1[1], W_IN3_RF)
        add_track(b, n, in3, 166.0, v1[1], 166.0, v2[1], W_IN3_RF)
        add_track(b, n, in3, 166.0, v2[1], v2[0], v2[1], W_IN3_RF)
        add_via(b, n, v2[0], v2[1])
        add_track(b, n, fcu, v2[0], v2[1], r15[0], r15[1], W_RF_TAP)
        add_gnd_stitches(b, v1[0], v1[1], [(-1.2, 0.0), (1.2, 0.0), (0.0, -1.2)])
        add_gnd_stitches(b, v2[0], v2[1], [(-1.2, 0.0), (1.2, 0.0), (0.0, 1.2)])

    if keep("rfout_in3", mut_rfout_in3)[0]:
        kept.append("RF_OUT In3")
    else:

        def mut_rfout_in3_bare(b):
            fcu = b.GetLayerID("F.Cu")
            in3 = b.GetLayerID("In3.Cu")
            fps = fps_map(b)
            n = "RF_OUT"
            u12 = pad_xy(b, "U12", "30", fps)
            r15 = pad_xy(b, "R15", "2", fps)
            v1 = (99.50, 95.80)
            v2 = (141.51, 36.80)
            add_track(b, n, fcu, u12[0], u12[1], v1[0], u12[1], W_RF_TAP)
            add_track(b, n, fcu, v1[0], u12[1], v1[0], v1[1], W_RF_TAP)
            add_via(b, n, v1[0], v1[1])
            add_track(b, n, in3, v1[0], v1[1], 170.0, v1[1], W_IN3_RF)
            add_track(b, n, in3, 170.0, v1[1], 170.0, v2[1], W_IN3_RF)
            add_track(b, n, in3, 170.0, v2[1], v2[0], v2[1], W_IN3_RF)
            add_via(b, n, v2[0], v2[1])
            add_track(b, n, fcu, v2[0], v2[1], r15[0], r15[1], W_RF_TAP)

        if keep("rfout_in3_bare", mut_rfout_in3_bare)[0]:
            kept.append("RF_OUT In3 bare")

    # +5V local stubs
    for tag, pts in [
        ("5v_r8", [(124.99, 116.8), (129.1625, 116.8), (129.1625, 115.0)]),
        ("5v_c23", [(132.45, 115.0), (130.69, 115.0), (130.69, 116.68)]),
        ("5v_c25", [(132.45, 115.0), (134.025, 115.0), (134.025, 116.0)]),
        ("5v_c19", [(133.98, 111.5), (136.08, 111.5), (136.08, 113.28)]),
        ("5v_fb4_via", [(40.375, 104.6), (40.375, 104.2), (39.975, 104.2)]),
    ]:
        if try_track(tag, "+5V", pts, W_HP)[0]:
            kept.append(f"+5V {tag}")

    # BAND_SEL: local U5-U7-U8 then J2 via In3
    def mut_band2(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        fps = fps_map(b)
        n = "BAND_SEL"
        u5 = pad_xy(b, "U5", "13", fps)
        u7 = pad_xy(b, "U7", "13", fps)
        u8 = pad_xy(b, "U8", "13", fps)
        v_u5 = (103.50, 108.37)
        v_u8 = (133.75, 64.00)
        v_u7 = (128.25, 57.50)
        add_track(b, n, fcu, u5[0], u5[1], v_u5[0], u5[1], W_SIG)
        add_via(b, n, v_u5[0], v_u5[1])
        add_track(b, n, in3, v_u5[0], v_u5[1], v_u5[0], 78.5, W_SIG)
        add_track(b, n, in3, v_u5[0], 78.5, v_u8[0], 78.5, W_SIG)
        add_track(b, n, in3, v_u8[0], 78.5, v_u8[0], v_u8[1], W_SIG)
        add_via(b, n, v_u8[0], v_u8[1])
        add_track(b, n, fcu, v_u8[0], v_u8[1], u8[0], u8[1], W_SIG)
        add_track(b, n, in3, v_u8[0], v_u8[1], v_u7[0], v_u8[1], W_SIG)
        add_track(b, n, in3, v_u7[0], v_u8[1], v_u7[0], v_u7[1], W_SIG)
        add_via(b, n, v_u7[0], v_u7[1])
        add_track(b, n, fcu, v_u7[0], v_u7[1], u7[0], u7[1], W_SIG)
        # J2 C11
        j2x, j2y = 37.62, 92.17
        add_track(b, n, in3, v_u5[0], v_u5[1], j2x, v_u5[1], W_SIG)
        add_track(b, n, in3, j2x, v_u5[1], j2x, j2y, W_SIG)

    if keep("band_in3", mut_band2)[0]:
        kept.append("BAND_SEL In3")
    else:
        # stepwise locals
        if try_track(
            "band_u5u8",
            "BAND_SEL",
            [(105.32, 108.368), (114.0, 108.368), (114.0, 62.312), (133.75, 62.312)],
        )[0]:
            kept.append("BAND_SEL U5-U8 F")
        if try_track(
            "band_u8u7",
            "BAND_SEL",
            [(133.75, 62.312), (133.75, 55.688), (128.25, 55.688)],
        )[0]:
            kept.append("BAND_SEL U8-U7 F")

    # RF_PA_ENABLE_VHF Q4-Q5-R6
    if try_track(
        "paen_vhf_q",
        "RF_PA_ENABLE_VHF",
        [(120.5625, 96.05), (120.5625, 95.5), (124.8625, 95.5), (124.8625, 96.05)],
    )[0]:
        kept.append("RF_PA_ENABLE_VHF Q4-Q5")
    if try_track(
        "paen_vhf_r6",
        "RF_PA_ENABLE_VHF",
        [(120.5625, 96.05), (120.99, 96.05), (120.99, 116.8)],
    )[0]:
        kept.append("RF_PA_ENABLE_VHF R6")

    def mut_paen_j2(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        n = "RF_PA_ENABLE_VHF"
        q4 = (120.5625, 96.05)
        j2 = (37.62, 89.63)
        v = (118.5, 96.05)
        add_track(b, n, fcu, q4[0], q4[1], v[0], v[1], W_SIG)
        add_via(b, n, v[0], v[1])
        add_track(b, n, in3, v[0], v[1], j2[0], v[1], W_SIG)
        add_track(b, n, in3, j2[0], v[1], j2[0], j2[1], W_SIG)

    if keep("paen_vhf_j2", mut_paen_j2)[0]:
        kept.append("RF_PA_ENABLE_VHF J2")

    # EN nets local
    en_tries = [
        ("u1en1", "Net-(U1-V_{EN1})", [(97.57, 49.458), (97.57, 44.92), (97.84, 44.92)]),
        ("u1en1r", "Net-(U1-V_{EN1})", [(97.57, 49.458), (92.83, 49.458), (92.83, 64.92)]),
        ("u2en2", "Net-(U2-V_{EN2})", [(136.95, 102.218), (136.95, 108.0), (133.02, 108.0)]),
        ("u2en2r", "Net-(U2-V_{EN2})", [(133.02, 108.0), (133.02, 119.8), (130.01, 119.8)]),
    ]
    for tag, net, pts in en_tries:
        if try_track(tag, net, pts)[0]:
            kept.append(net + " " + tag)

    # Q*-D local links
    qd = [
        ("q2d_q3", "Net-(Q2-D)", [(93.2575, 41.92), (95.3825, 41.92), (95.3825, 40.97)]),
        ("q2d_r3", "Net-(Q2-D)", [(93.2575, 41.92), (92.83, 41.92), (92.83, 61.92)]),
        ("q3d_r", "Net-(Q3-D)", [(91.81, 64.92), (95.81, 64.92)]),
        ("q3d_q", "Net-(Q3-D)", [(95.81, 64.92), (95.81, 41.92), (97.2575, 41.92)]),
        ("q5d_q6", "Net-(Q5-D)", [(126.7375, 97.0), (129.1625, 97.0), (129.1625, 96.05)]),
        ("q5d_r8", "Net-(Q5-D)", [(126.7375, 97.0), (126.01, 97.0), (126.01, 116.8)]),
        ("q6d_r", "Net-(Q6-D)", [(124.99, 119.8), (128.99, 119.8)]),
        ("q6d_q", "Net-(Q6-D)", [(128.99, 119.8), (128.99, 97.0), (131.0375, 97.0)]),
        ("q1d_u1", "Net-(Q1-D)", [(89.2575, 41.92), (89.2575, 50.17), (96.8575, 50.17)]),
        ("q1d_r2", "Net-(Q1-D)", [(96.8575, 50.17), (87.81, 50.17), (87.81, 64.92)]),
        ("q4d_u2", "Net-(Q4-D)", [(122.4375, 97.0), (135.7375, 97.0), (135.7375, 102.93)]),
        ("q4d_r7", "Net-(Q4-D)", [(135.7375, 102.93), (120.99, 102.93), (120.99, 119.8)]),
    ]
    for tag, net, pts in qd:
        if try_track(tag, net, pts)[0]:
            kept.append(f"{net} {tag}")

    # AIN locals + to U9
    if try_track("ain2_local", "Net-(U9-AIN2)", [(113.52, 40.5), (112.0, 40.5), (112.0, 39.99)])[0]:
        kept.append("AIN2 local")
    if try_track(
        "ain2_u9",
        "Net-(U9-AIN2)",
        [(113.52, 40.5), (113.52, 71.0), (152.15, 71.0)],
    )[0]:
        kept.append("AIN2 U9")
    else:

        def mut_ain2_in3(b):
            fcu = b.GetLayerID("F.Cu")
            in3 = b.GetLayerID("In3.Cu")
            n = "Net-(U9-AIN2)"
            v1 = (113.52, 42.0)
            v2 = (152.15, 69.5)
            add_track(b, n, fcu, 113.52, 40.5, v1[0], v1[1], W_SIG)
            add_via(b, n, v1[0], v1[1])
            add_track(b, n, in3, v1[0], v1[1], v2[0], v1[1], W_SIG)
            add_track(b, n, in3, v2[0], v1[1], v2[0], v2[1], W_SIG)
            add_via(b, n, v2[0], v2[1])
            add_track(b, n, fcu, v2[0], v2[1], 152.15, 71.0, W_SIG)

        if keep("ain2_in3", mut_ain2_in3)[0]:
            kept.append("AIN2 In3")

    if try_track(
        "ain1_u9",
        "Net-(U9-AIN1)",
        [(114.48, 36.5), (114.48, 71.0), (147.85, 71.0)],
    )[0]:
        kept.append("AIN1 U9")
    else:

        def mut_ain1_in3(b):
            fcu = b.GetLayerID("F.Cu")
            in3 = b.GetLayerID("In3.Cu")
            n = "Net-(U9-AIN1)"
            v1 = (114.48, 38.0)
            v2 = (147.85, 69.5)
            add_track(b, n, fcu, 114.48, 36.5, v1[0], v1[1], W_SIG)
            add_via(b, n, v1[0], v1[1])
            add_track(b, n, in3, v1[0], v1[1], v2[0], v1[1], W_SIG)
            add_track(b, n, in3, v2[0], v1[1], v2[0], v2[1], W_SIG)
            add_via(b, n, v2[0], v2[1])
            add_track(b, n, fcu, v2[0], v2[1], 147.85, 71.0, W_SIG)

        if keep("ain1_in3", mut_ain1_in3)[0]:
            kept.append("AIN1 In3")

    # RF_ATT_DATA U10-U11 + J2 (In3 already used historically)
    if try_track(
        "attd_u",
        "RF_ATT_DATA",
        [(86.0625, 96.68), (86.0625, 96.0), (93.0625, 96.0), (93.0625, 96.68)],
    )[0]:
        kept.append("RF_ATT_DATA U10-U11")

    def mut_attd_j2(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        n = "RF_ATT_DATA"
        u10 = (86.0625, 96.68)
        j2 = (35.08, 59.15)
        # reuse prior via sites if free: (84.4, 96.68)
        v = (84.40, 96.68)
        add_track(b, n, fcu, u10[0], u10[1], v[0], v[1], W_SIG)
        add_via(b, n, v[0], v[1])
        add_track(b, n, in3, v[0], v[1], j2[0], v[1], W_SIG)
        add_track(b, n, in3, j2[0], v[1], j2[0], j2[1], W_SIG)

    if keep("attd_j2", mut_attd_j2)[0]:
        kept.append("RF_ATT_DATA J2")

    # R11 / C35 local clusters near R15/R16
    if try_track("r11_r15", "Net-(R11-Pad2)", [(141.51, 31.5), (140.49, 31.5), (140.49, 34.0)])[0]:
        kept.append("R11-R15")
    if try_track("r11_r13", "Net-(R11-Pad2)", [(141.51, 31.5), (145.49, 31.5)])[0]:
        kept.append("R11-R13")
    if try_track("c35_r12r13", "Net-(C35-Pad1)", [(144.01, 31.5), (146.51, 31.5)])[0]:
        kept.append("C35 R12-R13")

    def mut_c35_long(b):
        fcu = b.GetLayerID("F.Cu")
        in3 = b.GetLayerID("In3.Cu")
        n = "Net-(C35-Pad1)"
        r12 = (144.01, 31.5)
        c35 = (108.59, 106.68)
        v1 = (144.01, 33.0)
        v2 = (108.59, 108.0)
        add_track(b, n, fcu, r12[0], r12[1], v1[0], v1[1], W_SIG)
        add_via(b, n, v1[0], v1[1])
        add_track(b, n, in3, v1[0], v1[1], 168.0, v1[1], W_SIG)
        add_track(b, n, in3, 168.0, v1[1], 168.0, v2[1], W_SIG)
        add_track(b, n, in3, 168.0, v2[1], v2[0], v2[1], W_SIG)
        add_via(b, n, v2[0], v2[1])
        add_track(b, n, fcu, v2[0], v2[1], c35[0], c35[1], W_SIG)

    if keep("c35_in3", mut_c35_long)[0]:
        kept.append("C35 In3")

    # GND vias one-per-pad
    dcur, _ = drc("pre_gnd", refill=False)
    gnd_unique = []
    seen = set()
    for u in dcur["unconnected_items"]:
        for it in u.get("items") or []:
            m = re.search(r"Pad (\S+) \[GND\] av (\S+) ", it.get("description", ""))
            if not m:
                continue
            num, ref = m.group(1), m.group(2)
            if (ref, num) in seen:
                continue
            seen.add((ref, num))
            pos = it.get("pos") or {}
            gnd_unique.append((ref, num, pos.get("x"), pos.get("y")))
    log(f"GND unconnected pads to try: {len(gnd_unique)}")
    gnd_kept = 0
    for ref, num, x, y in gnd_unique[:50]:
        if x is None:
            continue

        def mut_gnd(b, ref=ref, num=num, x=x, y=y):
            fps = fps_map(b)
            try:
                px, py = pad_xy(b, ref, num, fps)
            except KeyError:
                px, py = x, y
            add_via(b, "GND", px, py)

        if keep(f"gnd_{ref}_{num}", mut_gnd)[0]:
            kept.append(f"GND via {ref}.{num}")
            gnd_kept += 1
    log(f"GND vias kept: {gnd_kept}")

    # +3V3 vias
    dcur, _ = drc("pre_3v3", refill=False)
    p3_unique = []
    seen = set()
    for u in dcur["unconnected_items"]:
        for it in u.get("items") or []:
            m = re.search(r"Pad (\S+) \[\+3V3\] av (\S+) ", it.get("description", ""))
            if not m:
                continue
            num, ref = m.group(1), m.group(2)
            if (ref, num) in seen:
                continue
            seen.add((ref, num))
            pos = it.get("pos") or {}
            p3_unique.append((ref, num, pos.get("x"), pos.get("y")))
    log(f"+3V3 unconnected pads to try: {len(p3_unique)}")
    p3_kept = 0
    for ref, num, x, y in p3_unique[:50]:
        if x is None:
            continue

        def mut_3v3(b, ref=ref, num=num, x=x, y=y):
            fps = fps_map(b)
            try:
                px, py = pad_xy(b, ref, num, fps)
            except KeyError:
                px, py = x, y
            add_via(b, "+3V3", px, py)

        if keep(f"p3_{ref}_{num}", mut_3v3)[0]:
            kept.append(f"+3V3 via {ref}.{num}")
            p3_kept += 1
    log(f"+3V3 vias kept: {p3_kept}")

    df, cf = drc("final", refill=True)
    if cf.get("shorting_items", 0) > 0:
        snap_restore()
        df, cf = drc("final_ok", refill=True)
    assert cf.get("shorting_items", 0) == 0
    assert cf.get("courtyards_overlap", 0) == 0

    by = unconnected_by_net(df)
    plots = plot_cans()
    # refresh classification on final board as well for notes (still no DRU edits)
    class_rows_final = classify_violations(df)
    update_notes(c0, cf, kept, by, class_rows_final, plots)
    report = {
        "baseline": {k: c0.get(k, 0) for k in c0},
        "final": {k: cf.get(k, 0) for k in cf},
        "kept": kept,
        "sig": [(n, c) for n, c in by.most_common() if n not in ("GND", "+3V3")],
        "gnd": by.get("GND", 0),
        "p3v3": by.get("+3V3", 0),
        "plots": plots,
        "classification": class_rows_final,
    }
    (WORK / "report.json").write_text(json.dumps(report, indent=2))
    log("FINAL", {k: cf.get(k, 0) for k in ("shorting_items", "unconnected_items", "courtyards_overlap", "clearance", "track_width", "solder_mask_bridge")})
    log("kept count", len(kept))
    for n, c in report["sig"][:30]:
        log(f"  {c:4d}  {n}")
    log("done")


if __name__ == "__main__":
    main()
