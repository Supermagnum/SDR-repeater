#!/usr/bin/env python3
"""layout-v1 DRC cleanup after c211d26 (shorts already 0).

Fixes tracks_crossing (VHF/UHF vs PA_UHF_OUT) with In3 underpasses, then
reduces silk_over_copper by hiding tiny-part refs / nudging IC refs.

Preserves: shorting_items=0, RF1/RF_IN/PA_UHF_IN length gates (<=1.3x),
no vias on PA_UHF_OUT/PA_VHF_OUT, RF_IN outside SH2/SH4, locked SH/J/FB.

IMPORTANT: pcbnew Save() rewrites .kicad_pro — restore it after every save.
Do not --refill-zones for DRC (committed fills are intentional).
Extra GND stitch/links near RF were tried and reverted: they re-introduced
shorts / crossings via island connectivity; leave PE42820 pad–RF adjacency
as documented residual unconnected.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

import pcbnew

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
PRO = ROOT / "sdr-repeater.kicad_pro"
WORK = Path("/tmp/sdr-drc-cleanup")
WORK.mkdir(parents=True, exist_ok=True)


def mm(v: float) -> int:
    return pcbnew.FromMM(v)


def to_mm(v: int) -> float:
    return pcbnew.ToMM(v)


def V(x: float, y: float) -> pcbnew.VECTOR2I:
    return pcbnew.VECTOR2I(mm(x), mm(y))


def hypot(x0, y0, x1, y1) -> float:
    return math.hypot(x1 - x0, y1 - y0)


def netcode(board, name: str) -> int:
    return board.GetNetInfo().GetNetItem(name).GetNetCode()


def add_track(board, nc, a, b, w, layer) -> None:
    if hypot(*a, *b) < 0.02:
        return
    t = pcbnew.PCB_TRACK(board)
    t.SetStart(V(*a))
    t.SetEnd(V(*b))
    t.SetWidth(mm(w))
    t.SetLayer(layer)
    t.SetNetCode(nc)
    board.Add(t)


def add_via(board, nc, p, size=0.5, drill=0.25) -> None:
    v = pcbnew.PCB_VIA(board)
    v.SetPosition(V(*p))
    v.SetViaType(pcbnew.VIATYPE_THROUGH)
    v.SetDrill(mm(drill))
    v.SetWidth(mm(size))
    v.SetNetCode(nc)
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
    board.Add(v)


def delete_unique(board, pred) -> int:
    dead = []
    seen = set()
    for t in board.GetTracks():
        if not pred(t):
            continue
        u = t.m_Uuid.AsString()
        if u in seen:
            continue
        seen.add(u)
        dead.append(t)
    for t in dead:
        board.Delete(t)
    return len(dead)


def save_board(board, pro_bak: Path) -> None:
    board.Save(str(PCB))
    shutil.copy2(pro_bak, PRO)


def run_drc(out: Path) -> dict:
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
        check=False,
        capture_output=True,
    )
    return json.loads(out.read_text())


def summarize(d: dict) -> Counter:
    c = Counter(v.get("type", "?") for v in d.get("violations", []))
    c["unconnected_items"] = len(d.get("unconnected_items", []))
    return c


def length_ratio(board, name: str) -> tuple[float, float, float, int]:
    length = 0.0
    vias = 0
    pads = []
    for t in board.GetTracks():
        if t.GetNetname() != name:
            continue
        if t.GetClass() == "PCB_VIA":
            vias += 1
        else:
            length += to_mm(t.GetLength())
    for fp in board.GetFootprints():
        for p in fp.Pads():
            if p.GetNetname() == name:
                pads.append((to_mm(p.GetPosition().x), to_mm(p.GetPosition().y)))
    if len(pads) >= 2:
        xs = [p[0] for p in pads]
        ys = [p[1] for p in pads]
        straight = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    else:
        straight = 0.0
    ratio = length / straight if straight else 0.0
    return length, straight, ratio, vias


def fix_crossings(board) -> None:
    """VHF/UHF In3 underpasses under PA_UHF_OUT (no vias on PA outs)."""
    nc = netcode(board, "VHF")
    delete_unique(
        board,
        lambda t: (
            t.GetNetname() == "VHF"
            and t.GetClass() == "PCB_TRACK"
            and board.GetLayerName(t.GetLayer()) == "F.Cu"
            and (
                (
                    abs(to_mm(t.GetStart().x) - 123.4) < 0.05
                    and abs(to_mm(t.GetEnd().x) - 123.4) < 0.05
                    and min(to_mm(t.GetStart().y), to_mm(t.GetEnd().y)) < 55
                    and max(to_mm(t.GetStart().y), to_mm(t.GetEnd().y)) > 56
                )
                or (
                    abs(to_mm(t.GetStart().y) - 51.225) < 0.05
                    and abs(to_mm(t.GetEnd().y) - 51.225) < 0.05
                    and 123.2
                    <= min(to_mm(t.GetStart().x), to_mm(t.GetEnd().x))
                    and max(to_mm(t.GetStart().x), to_mm(t.GetEnd().x)) <= 124.6
                )
            )
        ),
    )
    v1, v2 = (123.4, 55.85), (124.5, 50.70)
    add_track(board, nc, (123.4, 58.0), v1, 0.3, pcbnew.F_Cu)
    add_via(board, nc, v1)
    add_track(board, nc, v1, (123.4, 50.70), 0.21, pcbnew.In3_Cu)
    add_track(board, nc, (123.4, 50.70), v2, 0.21, pcbnew.In3_Cu)
    add_via(board, nc, v2)
    add_track(board, nc, v2, (124.5, 51.225), 0.25, pcbnew.F_Cu)

    nc = netcode(board, "UHF")
    delete_unique(
        board,
        lambda t: (
            t.GetNetname() == "UHF"
            and t.GetClass() == "PCB_TRACK"
            and board.GetLayerName(t.GetLayer()) == "F.Cu"
            and (
                (130.3125, 59.25)
                in {
                    (round(to_mm(t.GetStart().x), 4), round(to_mm(t.GetStart().y), 4)),
                    (round(to_mm(t.GetEnd().x), 4), round(to_mm(t.GetEnd().y), 4)),
                }
                or (
                    (
                        abs(to_mm(t.GetStart().x) - 131.726714) < 0.05
                        or abs(to_mm(t.GetEnd().x) - 131.726714) < 0.05
                    )
                    and max(to_mm(t.GetStart().y), to_mm(t.GetEnd().y)) > 56.5
                )
            )
        ),
    )
    v3, v4 = (131.0, 62.5), (132.2, 55.4)
    add_track(board, nc, (130.3125, 59.25), (131.0, 59.25), 0.25, pcbnew.F_Cu)
    add_track(board, nc, (131.0, 59.25), v3, 0.25, pcbnew.F_Cu)
    add_via(board, nc, v3)
    add_track(board, nc, v3, (131.0, 55.4), 0.21, pcbnew.In3_Cu)
    add_track(board, nc, (131.0, 55.4), v4, 0.21, pcbnew.In3_Cu)
    add_via(board, nc, v4)
    add_track(board, nc, v4, (132.2, 55.1875), 0.3, pcbnew.F_Cu)
    add_track(board, nc, (132.2, 55.1875), (134.375, 55.1875), 1.2, pcbnew.F_Cu)


def fix_silk(board, drc: dict) -> int:
    silk = [v for v in drc.get("violations", []) if v.get("type") == "silk_over_copper"]
    refs = set()
    for v in silk:
        for it in v.get("items", []):
            m = re.search(r"av (\S+)", it.get("description", ""))
            if m:
                refs.add(m.group(1).rstrip(","))
    cx, cy = 110.0, 80.0
    n = 0
    for ref in refs:
        fp = board.FindFootprintByReference(ref)
        if not fp:
            continue
        if ref[0] in "RCL" or ref.startswith(("FB", "TH")):
            fp.Reference().SetVisible(False)
            n += 1
        elif ref.startswith(("U", "J", "SH", "FL", "Y", "Q", "D")):
            r = fp.Reference()
            x = to_mm(fp.GetPosition().x)
            y = to_mm(fp.GetPosition().y)
            dx, dy = x - cx, y - cy
            L = max(math.hypot(dx, dy), 1.0)
            r.SetTextPos(V(x + dx / L * 2.5, y + dy / L * 2.5))
            n += 1
    return n


def main() -> None:
    pro_bak = WORK / "sdr-repeater.kicad_pro.clean"
    shutil.copy2(PRO, pro_bak)
    bak = WORK / "pre-cleanup.kicad_pcb"
    shutil.copy2(PCB, bak)

    before = run_drc(WORK / "before.json")
    cb = summarize(before)
    print("BEFORE", {k: cb.get(k, 0) for k in [
        "shorting_items", "unconnected_items", "tracks_crossing", "clearance",
        "solder_mask_bridge", "track_width", "silk_over_copper",
    ]})

    board = pcbnew.LoadBoard(str(PCB))
    fix_crossings(board)
    save_board(board, pro_bak)

    mid = run_drc(WORK / "mid.json")
    cm = summarize(mid)
    print("AFTER crossings", {k: cm.get(k, 0) for k in [
        "shorting_items", "unconnected_items", "tracks_crossing", "clearance",
        "solder_mask_bridge", "track_width", "silk_over_copper",
    ]})
    if cm.get("shorting_items", 0) > 0 or cm.get("tracks_crossing", 0) > 0:
        shutil.copy2(bak, PCB)
        shutil.copy2(pro_bak, PRO)
        raise SystemExit("crossings fix failed — restored")

    board = pcbnew.LoadBoard(str(PCB))
    n = fix_silk(board, mid)
    print("silk adjusted", n)
    save_board(board, pro_bak)

    after = run_drc(WORK / "after.json")
    ca = summarize(after)
    print("AFTER silk", {k: ca.get(k, 0) for k in [
        "shorting_items", "unconnected_items", "tracks_crossing", "clearance",
        "solder_mask_bridge", "track_width", "silk_over_copper",
    ]})
    if ca.get("shorting_items", 0) > 0 or ca.get("tracks_crossing", 0) > 0:
        shutil.copy2(bak, PCB)
        shutil.copy2(pro_bak, PRO)
        raise SystemExit("silk pass failed — restored")

    board = pcbnew.LoadBoard(str(PCB))
    for name in ["RF1", "RF_IN", "PA_UHF_IN", "PA_UHF_OUT", "PA_VHF_OUT"]:
        length, straight, ratio, vias = length_ratio(board, name)
        print(f"GATE {name}: L={length:.2f} r={ratio:.3f} vias={vias}")
        if name in ("PA_UHF_OUT", "PA_VHF_OUT") and vias:
            raise SystemExit(f"vias on {name}")
        if name in ("RF1", "RF_IN", "PA_UHF_IN") and ratio > 1.301:
            raise SystemExit(f"{name} ratio {ratio:.3f}")

    print("done")


if __name__ == "__main__":
    main()
