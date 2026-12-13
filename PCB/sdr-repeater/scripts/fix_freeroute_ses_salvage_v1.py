#!/usr/bin/env python3
"""layout-v1: salvage Freerouting SES by MERGE (no Specctra replace).

Prior /tmp/sdr-freeroute board.ses completed (~55 min) but ImportSpecctraSES
raised shorting_items=3 (duplicate (type protect) copper) and was reverted.

This pass:
  1. Parse SES; drop (type protect) items and RF/GND/+3V3 nets
  2. MERGE new wires/vias onto the board via pcbnew (never wipe existing copper)
  3. Keep-if-better per net (shorts=0, cross=0, unconnected must not rise)
  4. GND/+3V3 one-via-per-pad keep-if-better; DRC; plots; notes

Prior shorts (for the record):
  1) +5V C25 @ (134.025,116) x EN2 F.Cu x=133.55  — caused by re-importing protect stub
  2-3) UHF via/track @ ~(131.15,59.5) x VHF F.Cu x=131.25 — side-effect of full SES replace
"""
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
NOTES = REPO / "docs" / "layout-notes.md"
IMG = REPO / "docs" / "img" / "layout"
WORK = Path("/tmp/sdr-freeroute-salvage")
WORK.mkdir(parents=True, exist_ok=True)
SNAP = WORK / "snap.kicad_pcb"

SES_SRC = Path("/tmp/sdr-freeroute/board_routes.ses")
if not SES_SRC.exists():
    SES_SRC = Path("/tmp/sdr-freeroute/board.ses")

# Specctra resolution in board_routes.ses: (resolution um 10) → coord/10000 = mm
SES_SCALE = 10000.0

CANS = {
    "SH1": (141.07, 51.92),
    "SH2": (94.32, 51.92),
    "SH3": (95.07, 104.68),
    "SH4": (141.20, 104.68),
}
HALF = 22.185
VIA_DRILL = 0.20
VIA_SIZE = 0.45

PA_MATCH_NETS = {
    "Net-(C1-Pad2)",
    "Net-(C3-Pad2)",
    "Net-(C6-Pad2)",
    "Net-(C10-Pad2)",
    "Net-(C15-Pad2)",
    "Net-(C17-Pad2)",
    "Net-(C20-Pad2)",
    "Net-(C24-Pad2)",
    "Net-(C26-Pad2)",
}

SKIP_NETS = {
    "GND",
    "+3V3",
    "+5V",  # SES new-copper empty after protect strip; avoid any residual
    "+12V_PA",
    "UHF",
    "VHF",
    "VHF{slash}UHF-OUT",
    "RF_IN",
    "RF_OUT",
    "RF1",
    "RF2",
    "RF-antenna",
    "PA_UHF_IN",
    "PA_UHF_OUT",
    "PA_VHF_IN",
    "PA_VHF_OUT",
    "RFC",
    "RF_IN_ATT",
    "/RFIC/rf",
    "/Attunators/att-rf",
    "Net-(U5-RFC)",
    "Net-(L14-Pad2)",
    "Net-(C36-Pad2)",
    "Net-(R11-Pad2)",
    "Net-(C29-Pad2)",
    "Net-(C31-Pad2)",
} | PA_MATCH_NETS

RF_KEYS = ("RF", "VHF", "UHF", "PA_", "antenna", "Att", "RFC", "/RFIC")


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


def any_can(x, y):
    return any(abs(x - c[0]) <= HALF and abs(y - c[1]) <= HALF for c in CANS.values())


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


def drc(tag, refill=True, save_board=False):
    out = WORK / f"{tag}.json"
    cmd = ["kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "--output", str(out)]
    if refill:
        cmd.append("--refill-zones")
    if save_board:
        cmd.append("--save-board")
    cmd.append(str(PCB))
    log("DRC", tag)
    subprocess.run(cmd, check=False, capture_output=True, text=True)
    data = json.loads(out.read_text())
    counts = Counter(v["type"] for v in data.get("violations", []))
    counts["unconnected_items"] = len(data.get("unconnected_items", []))
    for k in ("shorting_items", "tracks_crossing", "courtyards_overlap", "clearance", "track_width", "solder_mask_bridge"):
        counts.setdefault(k, 0)
    return data, counts


def is_rf_net(name: str) -> bool:
    return bool(name) and any(k in name for k in RF_KEYS)


def _sexpr_end(s: str, start: int) -> int:
    depth = 0
    j = start
    while j < len(s):
        if s[j] == "(":
            depth += 1
        elif s[j] == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return len(s)


def parse_ses_new_copper(ses_text: str) -> dict[str, dict]:
    """Return {net: {'wires':[(layer,w,[(x,y)...])], 'vias':[(x,y,drill_hint)]}} excluding protect."""
    i = ses_text.find("(network_out")
    if i < 0:
        raise RuntimeError("no network_out")
    end = _sexpr_end(ses_text, i)
    section = ses_text[i:end]
    result = {}
    k = 0
    while k < len(section):
        if section.startswith("(net ", k):
            p = _sexpr_end(section, k)
            block = section[k:p]
            m = re.match(r'\(net\s+"([^"]+)"|\(net\s+(\S+)', block)
            if not m:
                k = p
                continue
            name = m.group(1) or m.group(2)
            wires = []
            vias = []
            # walk wire/via items
            j = 0
            while j < len(block):
                if block.startswith("(wire", j) or block.startswith("(via", j):
                    je = _sexpr_end(block, j)
                    item = block[j:je]
                    j = je
                    if "(type protect)" in item:
                        continue
                    if item.startswith("(via"):
                        # (via "padstack" X Y ...)
                        vm = re.search(r'\(via\s+"[^"]+"\s+(-?\d+)\s+(-?\d+)', item)
                        if vm:
                            x = abs(int(vm.group(1))) / SES_SCALE  # SES y often negative
                            y = abs(int(vm.group(2))) / SES_SCALE
                            vias.append((x, y))
                    else:
                        pm = re.search(
                            r"\(path\s+(\S+)\s+(\d+)\s+([\d\s.\-]+)\)",
                            item,
                        )
                        if pm:
                            layer = pm.group(1)
                            w = int(pm.group(2)) / SES_SCALE
                            nums = [float(t) for t in pm.group(3).split()]
                            pts = [(abs(nums[i]) / SES_SCALE, abs(nums[i + 1]) / SES_SCALE) for i in range(0, len(nums), 2)]
                            if len(pts) >= 2:
                                wires.append((layer, w, pts))
                else:
                    j += 1
            if wires or vias:
                result[name] = {"wires": wires, "vias": vias}
            k = p
        else:
            k += 1
    return result


def layer_id(board, name: str):
    # SES uses F.Cu In2.Cu etc.
    return board.GetLayerID(name)


def already_has_track(board, net, layer, x0, y0, x1, y1, tol=0.05):
    for t in board.GetTracks():
        if t.Type() == pcbnew.PCB_VIA_T or t.GetNetname() != net:
            continue
        if t.GetLayer() != layer:
            continue
        a, e = t.GetStart(), t.GetEnd()
        ax, ay = to_mm(a.x), to_mm(a.y)
        ex, ey = to_mm(e.x), to_mm(e.y)
        if (
            hypot(ax, ay, x0, y0) < tol
            and hypot(ex, ey, x1, y1) < tol
        ) or (
            hypot(ax, ay, x1, y1) < tol
            and hypot(ex, ey, x0, y0) < tol
        ):
            return True
    return False


def already_has_via(board, net, x, y, tol=0.15):
    for t in board.GetTracks():
        if t.Type() != pcbnew.PCB_VIA_T or t.GetNetname() != net:
            continue
        vx, vy = to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)
        if hypot(vx, vy, x, y) < tol:
            return True
    return False


def add_track(board, net, layer, x0, y0, x1, y1, w):
    tr = pcbnew.PCB_TRACK(board)
    tr.SetStart(V(x0, y0))
    tr.SetEnd(V(x1, y1))
    tr.SetWidth(mm(max(w, 0.10)))
    tr.SetLayer(layer)
    ni = board.GetNetInfo().GetNetItem(net)
    if ni:
        tr.SetNet(ni)
    board.Add(tr)
    return tr


def add_via(board, net, x, y, drill=VIA_DRILL, size=VIA_SIZE):
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(V(x, y))
    v.SetViaType(pcbnew.VIATYPE_THROUGH)
    v.SetDrill(mm(drill))
    v.SetWidth(mm(size))
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    ni = board.GetNetInfo().GetNetItem(net)
    if ni:
        v.SetNet(ni)
    board.Add(v)
    return v


def merge_net_copper(board, net, copper, allowed_layers):
    """Add SES wires/vias for net; skip duplicates and forbidden layers/in-can In2."""
    added_w = added_v = skipped = 0
    for layer_name, w, pts in copper["wires"]:
        if layer_name not in allowed_layers and layer_name != "In2.Cu":
            skipped += 1
            continue
        lid = layer_id(board, layer_name)
        if lid < 0:
            skipped += 1
            continue
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            mid = ((x0 + x1) / 2, (y0 + y1) / 2)
            if layer_name == "In2.Cu" and any_can(*mid):
                skipped += 1
                continue
            if already_has_track(board, net, lid, x0, y0, x1, y1):
                skipped += 1
                continue
            add_track(board, net, lid, x0, y0, x1, y1, w)
            added_w += 1
    for x, y in copper["vias"]:
        if already_has_via(board, net, x, y):
            skipped += 1
            continue
        add_via(board, net, x, y)
        added_v += 1
    return added_w, added_v, skipped


def unconnected_by_net(drc_json):
    by = Counter()
    for u in drc_json.get("unconnected_items", []):
        nets = set()
        for it in u.get("items") or []:
            m = re.search(r"\[([^\]]+)\]", it.get("description", ""))
            if m:
                nets.add(m.group(1))
        for n in nets or ["UNKNOWN"]:
            by[n] += 1
    return by


def short_details(drc_json):
    out = []
    for v in drc_json.get("violations", []):
        if v["type"] != "shorting_items":
            continue
        items = [{"desc": it.get("description"), "pos": it.get("pos"), "uuid": it.get("uuid")} for it in v.get("items") or []]
        out.append({"description": v.get("description"), "items": items})
    return out


def add_power_vias(max_each=20):
    added = {"GND": 0, "+3V3": 0}
    for net in ("GND", "+3V3"):
        b = LoadBoard()
        cands = []
        for fp in b.GetFootprints():
            for p in fp.Pads():
                if p.GetNetname() != net:
                    continue
                x, y = to_mm(p.GetPosition().x), to_mm(p.GetPosition().y)
                near = any(
                    t.Type() == pcbnew.PCB_VIA_T
                    and t.GetNetname() == net
                    and hypot(x, y, to_mm(t.GetPosition().x), to_mm(t.GetPosition().y)) < 0.55
                    for t in b.GetTracks()
                )
                if near:
                    continue
                cands.append((x, y, fp.GetReference(), p.GetNumber()))
        cands.sort()
        for x, y, ref, pn in cands[: max_each * 3]:
            if added[net] >= max_each:
                break
            snap_save()
            b = LoadBoard()
            add_via(b, net, x, y)
            save(b)
            _, c = drc(f"via_{net}_{added[net]}", refill=True)
            if c["shorting_items"] or c["tracks_crossing"]:
                log(f"  drop via {net} {ref}.{pn}")
                snap_restore()
                continue
            added[net] += 1
            log(f"  keep via {net} {ref}.{pn} @({x:.2f},{y:.2f})")
            snap_save()
    return added


def plot_cans():
    from PIL import Image, ImageDraw

    board = LoadBoard()
    ncs = board.GetNetClasses()
    for n in ("Net-(C29-Pad2)", "Net-(C31-Pad2)", "VHF{slash}UHF-OUT", "UHF", "VHF"):
        ni = board.GetNetInfo().GetNetItem(n)
        if ni:
            try:
                ni.SetNetClass(ncs["RF_50_LONG"])
            except Exception:
                pass
    fcu = board.GetLayerID("F.Cu")
    SCALE, MARGIN = 18, 3.0

    def net_color(net):
        if not net:
            return (80, 80, 80)
        if net == "GND":
            return (60, 60, 60)
        if net.startswith("+") or net.startswith("VR_"):
            return (220, 60, 60)
        ni = board.GetNetInfo().GetNetItem(net)
        cls = (ni.GetNetClassName() if ni else "") or ""
        if "PA_MATCH" in cls or net in PA_MATCH_NETS:
            return (240, 160, 40)
        if any(s in cls for s in ("RF_50", "RF_LOCAL")) or is_rf_net(net):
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
        written.append(str(out))
        log("wrote", out)
    return written


def update_notes(c0, cf, shorts0, kept, rejected, vias, by, plots, mode):
    marker = "## Freerouting SES salvage (from `6bab0ab`)"
    lines = [
        "",
        marker,
        "",
        "Salvage of `/tmp/sdr-freeroute/board.ses` (prior `-mp 30`, ~55 min). Full",
        "`ImportSpecctraSES` was unsafe (re-imported `(type protect)` duplicates → 3 shorts,",
        "and replace-style import wiped nets). This pass **merges** new SES copper only.",
        "",
        "### Prior shorts (reverted import)",
        "",
        "1. `+5V` C25.1 @ (134.025, 116) × `Net-(U2-V_{EN2})` F.Cu @ x=133.55 — duplicate protect stub",
        "2–3. `UHF` via/track @ ~(131.15, 59.5) × `VHF` F.Cu @ x=131.25 — SES replace side-effect",
        "",
        "### Method",
        "",
        f"- Mode: **{mode}** (pcbnew merge; skip protect items; skip RF/GND/+3V3)",
        f"- SES nets kept (improved unconnected, no shorts): **{len(kept)}**",
        f"- Rejected: **{len(rejected)}**",
        "- Kept: " + ", ".join(f"`{n}`" for n in kept[:40]) + (" …" if len(kept) > 40 else ""),
        "",
        f"### Power vias kept: GND={vias.get('GND', 0)} +3V3={vias.get('+3V3', 0)}",
        "",
        "### DRC",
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
        "Script: `PCB/sdr-repeater/scripts/fix_freeroute_ses_salvage_v1.py`.",
        "Plots: " + ", ".join(f"`{Path(p).relative_to(REPO)}`" for p in plots) + ".",
        "",
    ]
    text = NOTES.read_text()
    if marker in text:
        text = text.split(marker)[0].rstrip() + "\n"
    NOTES.write_text(text + "\n".join(lines))
    log("updated", NOTES)


def main():
    if not SES_SRC.exists():
        raise SystemExit(f"missing SES {SES_SRC}")
    shutil.copy2(PRO, WORK / "pro.edited")
    snap_save()

    prior = Path("/tmp/sdr-freeroute/after_freeroute.json")
    shorts0 = short_details(json.loads(prior.read_text())) if prior.exists() else []
    log("prior shorts:", len(shorts0))

    d0, c0 = drc("before", refill=True)
    log("BEFORE", dict(c0))
    unc0 = c0["unconnected_items"]
    assert c0["shorting_items"] == 0 and c0["tracks_crossing"] == 0

    ses = SES_SRC.read_text()
    copper = parse_ses_new_copper(ses)
    log(f"SES nets with new copper: {len(copper)}")
    candidates = sorted(n for n in copper if n not in SKIP_NETS and not is_rf_net(n))
    log(f"merge candidates: {len(candidates)}")

    allowed = {"F.Cu", "In3.Cu", "In2.Cu"}
    kept = []
    rejected = []
    # Prefer nets that were unconnected before
    by0 = unconnected_by_net(d0)
    candidates.sort(key=lambda n: (-by0.get(n, 0), n))

    for net in candidates:
        snap_save()
        b = LoadBoard()
        aw, av, sk = merge_net_copper(b, net, copper[net], allowed)
        if aw == 0 and av == 0:
            log(f"  SKIP {net!r} (nothing new to add)")
            rejected.append(net)
            snap_restore()
            continue
        save(b)
        d, c = drc(f"merge_{len(kept)}", refill=True)
        if c["shorting_items"] or c["tracks_crossing"] or c["unconnected_items"] > unc0:
            # also reject if this net's own unconnected got worse while global rose
            log(
                f"  REJECT {net!r} +w={aw} +v={av} shorts={c['shorting_items']} "
                f"cross={c['tracks_crossing']} unc={c['unconnected_items']} (was {unc0})"
            )
            rejected.append(net)
            snap_restore()
            continue
        # Accept if unc dropped or stayed and shorts clean; prefer drop
        log(f"  KEEP {net!r} +w={aw} +v={av} unc {unc0}->{c['unconnected_items']}")
        kept.append(net)
        unc0 = c["unconnected_items"]
        snap_save()

    d1, c1 = drc("after_merge", refill=True)
    log("AFTER MERGE", dict(c1), "kept", len(kept))
    if c1["shorting_items"] or c1["tracks_crossing"]:
        log("merge left shorts — abort")
        snap_restore()
        raise SystemExit(2)

    vias = add_power_vias(max_each=20)
    df, cf = drc("final", refill=True, save_board=True)
    log("FINAL", dict(cf))
    if cf["shorting_items"] or cf["tracks_crossing"]:
        snap_restore()
        df, cf = drc("final2", refill=True, save_board=True)

    by = unconnected_by_net(df)
    plots = plot_cans()
    pro_restore()
    update_notes(c0, cf, shorts0, kept, rejected, vias, by, plots, "merge-new-copper")
    summary = {
        "before": dict(c0),
        "final": dict(cf),
        "kept_nets": kept,
        "rejected": rejected,
        "vias": vias,
        "unconnected": dict(by),
        "unc_dropped": cf["unconnected_items"] < c0["unconnected_items"],
    }
    (WORK / "summary.json").write_text(json.dumps(summary, indent=2))
    log("done unc", c0["unconnected_items"], "->", cf["unconnected_items"], "kept", len(kept))
    if cf["shorting_items"] or cf["tracks_crossing"]:
        raise SystemExit(2)
    if cf["unconnected_items"] >= c0["unconnected_items"]:
        raise SystemExit(3)


if __name__ == "__main__":
    main()
