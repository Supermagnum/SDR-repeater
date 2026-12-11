#!/usr/bin/env python3
"""layout-v1: +3V3 In3 zones (pri 10) + vias; GND vias one-by-one.

Keep shorting_items=0. Restore .kicad_pro after pcbnew save.
No GND tracks. Refill after every via before DRC. Snapshot rollback on fail.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

os.environ.setdefault("WX_LOG_LEVEL", "0")

import pcbnew

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
PRO = ROOT / "sdr-repeater.kicad_pro"
WORK = Path("/tmp/sdr-drc-cleanup")
WORK.mkdir(parents=True, exist_ok=True)
PRO_BAK = WORK / "sdr-repeater.kicad_pro.clean"
SNAP = WORK / "snap.kicad_pcb"

VIA_SIZE = 0.45
VIA_DRILL = 0.20
VIA_R = VIA_SIZE / 2
TRACK_W = 0.30

# (name, bbox, local_clearance_mm)
ZONES_3V3 = [
    ("PWR_LEFT", (30.0, 92.0, 56.0, 112.5), 0.5),
    ("SH3_CORE", (76.0, 96.0, 112.0, 121.5), 0.5),
    ("SH3_RPACK", (95.0, 88.5, 108.5, 96.0), 0.35),
    ("TOP_TEMP", (109.0, 32.5, 115.5, 41.5), 0.2),
    ("TOP_ADC", (146.0, 35.0, 155.0, 73.0), 0.35),
    ("R2", (87.0, 63.0, 91.0, 67.0), 0.2),
    ("SH1_U6", (124.5, 67.0, 129.5, 71.5), 0.2),
    ("SH1_U7", (127.5, 53.5, 132.5, 58.5), 0.2),
    ("SH1_U8", (130.5, 60.5, 137.5, 69.5), 0.2),
    ("R7", (125.0, 117.0, 130.5, 121.5), 0.2),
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
    devnull = open(os.devnull, "w")
    old = os.dup(2)
    try:
        os.dup2(devnull.fileno(), 2)
        yield
    finally:
        os.dup2(old, 2)
        os.close(old)
        devnull.close()


def LoadBoard(path=PCB):
    with quiet_wx():
        return pcbnew.LoadBoard(str(path))


def save(board):
    board.Save(str(PCB))
    shutil.copy2(PRO_BAK, PRO)


def snap_save():
    shutil.copy2(PCB, SNAP)


def snap_restore():
    shutil.copy2(SNAP, PCB)
    shutil.copy2(PRO_BAK, PRO)


def drc(tag):
    out = WORK / f"{tag}.json"
    subprocess.run(
        [
            "kicad-cli",
            "pcb",
            "drc",
            "--format",
            "json",
            "--severity-all",
            "--output",
            str(out),
            str(PCB),
        ],
        capture_output=True,
    )
    d = json.loads(out.read_text())
    c = Counter(v["type"] for v in d["violations"])
    c["unconnected_items"] = len(d["unconnected_items"])
    return d, c


def via_clash(board, x, y, tol=0.55):
    for t in board.GetTracks():
        if t.GetClass() != "PCB_VIA":
            continue
        if hypot(to_mm(t.GetPosition().x), to_mm(t.GetPosition().y), x, y) < tol:
            return True
    return False


def seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return hypot(px, py, x1, y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
    return hypot(px, py, x1 + t * dx, y1 + t * dy)


def build_pad_index(board):
    pads = []
    for fp in board.GetFootprints():
        for p in fp.Pads():
            pads.append(
                (
                    p.GetNetname(),
                    to_mm(p.GetPosition().x),
                    to_mm(p.GetPosition().y),
                    max(to_mm(p.GetSize().x), to_mm(p.GetSize().y)) / 2,
                )
            )
    return pads


def build_track_index(board):
    segs = []
    for t in board.GetTracks():
        if t.GetClass() != "PCB_TRACK":
            continue
        segs.append(
            (
                t.GetNetname(),
                board.GetLayerName(t.GetLayer()),
                to_mm(t.GetStart().x),
                to_mm(t.GetStart().y),
                to_mm(t.GetEnd().x),
                to_mm(t.GetEnd().y),
                to_mm(t.GetWidth()),
            )
        )
    return segs


def site_ok(x, y, net, pads, segs, min_clr=0.15):
    for pnet, px, py, pr in pads:
        if pnet == net:
            continue
        if hypot(x, y, px, py) < pr + VIA_R + min_clr:
            return False
    for tnet, layer, x1, y1, x2, y2, w in segs:
        if tnet == net:
            continue
        if layer not in ("F.Cu", "In3.Cu"):
            continue
        clr = 0.55 if any(k in tnet for k in ("RF", "PA_", "VHF", "UHF", "/RFIC", "ATT")) else min_clr
        if seg_dist(x, y, x1, y1, x2, y2) < w / 2 + VIA_R + clr:
            return False
    return True


def in_zone(x, y, margin=0.25):
    for name, (x0, y0, x1, y1), _clr in ZONES_3V3:
        if x0 + margin <= x <= x1 - margin and y0 + margin <= y <= y1 - margin:
            return name
    return None


def zone_hit(board, net, x, y, layer=pcbnew.In3_Cu):
    pt = V(x, y)
    for z in board.Zones():
        if z.GetNetname() != net:
            continue
        if not z.IsOnLayer(layer):
            continue
        if z.HitTestFilledArea(layer, pt):
            return True
    return False


def nearest_zone_point(px, py, inset=0.4):
    best = None
    best_d = 1e9
    for name, (x0, y0, x1, y1), _ in ZONES_3V3:
        cx = min(max(px, x0 + inset), x1 - inset)
        cy = min(max(py, y0 + inset), y1 - inset)
        d = hypot(px, py, cx, cy)
        if d < best_d:
            best_d = d
            best = (cx, cy, name, d)
    return best


def add_zones(board):
    ni = board.GetNetInfo().GetNetItem("+3V3")
    for name, (x0, y0, x1, y1), clr in ZONES_3V3:
        z = pcbnew.ZONE(board)
        z.SetNet(ni)
        z.SetLayer(pcbnew.In3_Cu)
        z.SetAssignedPriority(10)
        z.SetLocalClearance(mm(clr))
        z.SetMinThickness(mm(0.2))
        z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
        z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
        z.SetZoneName(f"+3V3_{name}")
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            z.AppendCorner(V(x, y), -1)
        board.Add(z)
        log(f"  zone {name} clr={clr} net={z.GetNetname()}")


def candidates(px, py, cx, cy, require_zone, max_track):
    L = math.hypot(px - cx, py - cy) or 1.0
    cands = []
    for dist in (0.9, 1.1, 1.3, 0.7, 1.5):
        cands.append((px + (px - cx) / L * dist, py + (py - cy) / L * dist))
    for dx, dy in (
        (0.9, 0), (-0.9, 0), (0, 0.9), (0, -0.9),
        (0.75, 0.75), (-0.75, 0.75), (0.75, -0.75), (-0.75, -0.75),
        (1.2, 0), (-1.2, 0), (0, 1.2), (0, -1.2),
    ):
        cands.append((px + dx, py + dy))
    if require_zone and not in_zone(px, py, margin=0.0):
        nz = nearest_zone_point(px, py)
        if nz and nz[3] <= max_track:
            ox, oy, _, _ = nz
            cands.insert(0, (ox, oy))
            for dx, dy in ((0.4, 0), (-0.4, 0), (0, 0.4), (0, -0.4)):
                cands.append((ox + dx, oy + dy))
    if require_zone:
        cands = [q for q in cands if in_zone(*q)]
    cands.sort(key=lambda q: hypot(px, py, *q))
    return cands


def clearance_bad_for_via(d, ox, oy, px, py, net):
    """True if a real (non-zone) clearance involves the new via/track."""
    for viol in d["violations"]:
        if viol["type"] != "clearance":
            continue
        items = viol.get("items") or []
        descs = " ".join((it.get("description") or "") for it in items)
        near = False
        for it in items:
            pos = it.get("pos") or {}
            if abs(pos.get("x", -999) - ox) < 0.15 and abs(pos.get("y", -999) - oy) < 0.15:
                near = True
            if abs(pos.get("x", -999) - px) < 0.15 and abs(pos.get("y", -999) - py) < 0.15:
                near = True
        if not near:
            continue
        # zone-only antipad noise
        if ("Sone" in descs or "Zone" in descs) and "Pad" not in descs and "Spor" not in descs and "Track" not in descs:
            continue
        if "Pad" in descs or "Spor" in descs or "Track" in descs:
            return True
    return False


def try_place_via(net, px, py, cx, cy, require_zone=False, allow_track=True, max_track=8.0):
    board = LoadBoard()
    pads = build_pad_index(board)
    segs = build_track_index(board)
    for ox, oy in candidates(px, py, cx, cy, require_zone, max_track):
        dist = hypot(px, py, ox, oy)
        if dist > max_track:
            continue
        if require_zone and not in_zone(ox, oy):
            continue
        if require_zone and not zone_hit(board, net, ox, oy):
            continue
        if via_clash(board, ox, oy):
            continue
        if not site_ok(ox, oy, net, pads, segs):
            continue
        snap_save()
        b = LoadBoard()
        ni = b.GetNetInfo().GetNetItem(net)
        v = pcbnew.PCB_VIA(b)
        v.SetPosition(V(ox, oy))
        v.SetViaType(pcbnew.VIATYPE_THROUGH)
        v.SetDrill(mm(VIA_DRILL))
        v.SetWidth(mm(VIA_SIZE))
        v.SetNet(ni)
        v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        b.Add(v)
        if allow_track and dist > 0.12:
            tr = pcbnew.PCB_TRACK(b)
            tr.SetStart(V(px, py))
            tr.SetEnd(V(ox, oy))
            tr.SetWidth(mm(TRACK_W))
            tr.SetLayer(pcbnew.F_Cu)
            tr.SetNet(ni)
            b.Add(tr)
        pcbnew.ZONE_FILLER(b).Fill(b.Zones())
        save(b)
        d, c = drc("try")
        bad = c.get("shorting_items", 0) > 0 or c.get("tracks_crossing", 0) > 0
        if not bad and clearance_bad_for_via(d, ox, oy, px, py, net):
            bad = True
        if bad:
            snap_restore()
            continue
        return True, ox, oy
    return False, None, None


def unconnected_pads(d, net):
    out = []
    seen = set()
    for v in d["unconnected_items"]:
        if not any(f"[{net}]" in (it.get("description") or "") for it in v["items"]):
            continue
        for it in v["items"]:
            m = re.search(rf"Pad (\S+) \[{re.escape(net)}\] av (\S+)", it.get("description") or "")
            if not m:
                continue
            key = (m.group(2), m.group(1))
            if key in seen:
                continue
            seen.add(key)
            out.append((m.group(2), m.group(1), it["pos"]["x"], it["pos"]["y"]))
    return out


def main():
    shutil.copy2(PRO, PRO_BAK)
    bak = WORK / "pre_3v3_gnd.kicad_pcb"
    shutil.copy2(PCB, bak)

    before, cb = drc("before")
    log(
        "BEFORE",
        {
            k: cb.get(k, 0)
            for k in [
                "shorting_items",
                "unconnected_items",
                "tracks_crossing",
                "clearance",
                "solder_mask_bridge",
                "track_width",
                "silk_over_copper",
            ]
        },
    )
    assert cb.get("shorting_items", 0) == 0

    log("1) +3V3 zones")
    b = LoadBoard()
    add_zones(b)
    save(b)
    b = LoadBoard()
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    save(b)
    _, c = drc("zones_filled")
    assert c.get("shorting_items", 0) == 0
    log("  zones filled ok")
    snap_save()

    log("2) +3V3 vias")
    pads = []
    b = LoadBoard()
    for fp in b.GetFootprints():
        for p in fp.Pads():
            if p.GetNetname() != "+3V3":
                continue
            if fp.GetReference() == "C45":
                log("  SKIP C45.1 (RF_IN overlaps pad)")
                continue
            pads.append(
                (
                    fp.GetReference(),
                    p.GetNumber(),
                    to_mm(p.GetPosition().x),
                    to_mm(p.GetPosition().y),
                    to_mm(fp.GetPosition().x),
                    to_mm(fp.GetPosition().y),
                )
            )
    pads.sort(key=lambda r: (r[3], r[2]))

    kept3, drop3 = [], []
    for ref, num, px, py, cx, cy in pads:
        ok, ox, oy = try_place_via("+3V3", px, py, cx, cy, require_zone=True, allow_track=True)
        if ok:
            kept3.append((ref, num, ox, oy))
            log(f"  KEEP +3V3 {ref}.{num} ({ox:.2f},{oy:.2f})")
            snap_save()
        else:
            drop3.append((ref, num))
            log(f"  DROP +3V3 {ref}.{num}")
    log(f"  +3V3 vias kept={len(kept3)} dropped={len(drop3)}")

    d, c = drc("pre_gnd")
    log(
        "  pre_gnd",
        {k: c.get(k, 0) for k in ["shorting_items", "unconnected_items", "tracks_crossing", "clearance"]},
    )
    assert c.get("shorting_items", 0) == 0
    u3 = len(unconnected_pads(d, "+3V3"))
    log(f"  +3V3 unconnected pads={u3}")
    shutil.copy2(PCB, WORK / "ok_3v3.kicad_pcb")
    snap_save()

    log("3) GND vias one-by-one")
    gnd_pads = unconnected_pads(d, "GND")
    log(f"  candidates {len(gnd_pads)}")
    keptg, dropg = [], []
    for ref, num, px, py in gnd_pads:
        fp = LoadBoard().FindFootprintByReference(ref)
        if not fp:
            dropg.append((ref, num, "no_fp"))
            log(f"  DROP GND {ref}.{num} no_fp")
            continue
        cx, cy = to_mm(fp.GetPosition().x), to_mm(fp.GetPosition().y)
        ok, ox, oy = try_place_via("GND", px, py, cx, cy, require_zone=False, allow_track=False, max_track=1.8)
        if ok:
            keptg.append((ref, num, ox, oy))
            log(f"  KEEP GND {ref}.{num} ({ox:.2f},{oy:.2f})")
            snap_save()
        else:
            dropg.append((ref, num, "rejected"))
            log(f"  DROP GND {ref}.{num}")
    log(f"  GND vias kept={len(keptg)} dropped={len(dropg)}")

    log("4) final refill")
    b = LoadBoard()
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    save(b)
    final, cf = drc("final")
    log(
        "FINAL",
        {
            k: cf.get(k, 0)
            for k in [
                "shorting_items",
                "unconnected_items",
                "tracks_crossing",
                "clearance",
                "solder_mask_bridge",
                "track_width",
                "silk_over_copper",
                "starved_thermal",
            ]
        },
    )
    if cf.get("shorting_items", 0) > 0:
        for v in final["violations"]:
            if v["type"] == "shorting_items":
                log("SHORT", [it.get("description") for it in v["items"]])
        shutil.copy2(bak, PCB)
        shutil.copy2(PRO_BAK, PRO)
        raise SystemExit("final shorts")

    u3 = len(unconnected_pads(final, "+3V3"))
    ug = len(unconnected_pads(final, "GND"))
    log(f"unconnected +3V3={u3} GND={ug} total={cf['unconnected_items']}")
    json.dump(
        {
            "before": dict(cb),
            "final": dict(cf),
            "kept_3v3": kept3,
            "drop_3v3": drop3,
            "kept_gnd": keptg,
            "drop_gnd": dropg,
            "u3": u3,
            "ug": ug,
        },
        open(WORK / "via_report.json", "w"),
        indent=2,
    )
    log("done")


if __name__ == "__main__":
    main()
