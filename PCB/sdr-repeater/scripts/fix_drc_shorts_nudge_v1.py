#!/usr/bin/env python3
"""Local DRC short cleanup for layout-v1 (keep-if-better).

Clears VHF/UHF-OUT <-> C33 by rotating C33 so the signal pad faces the
trunk, with L13 micro-nudge for courtyards. Optionally necks RF1 middle
segment (EP short may remain). Does NOT rewrite RF_IN alley or PA trunks
(those rewrites inflate shorts via In1 keepout refill).

Locked SH/J/FB/holes/outline untouched.
"""
from __future__ import annotations

import json
import math
import subprocess
from collections import Counter
from pathlib import Path

import pcbnew

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
WORK = Path("/tmp/sdr-drc-nudge")
WORK.mkdir(parents=True, exist_ok=True)

NECK = pcbnew.FromMM(0.20)


def mm(v: float) -> int:
    return pcbnew.FromMM(v)


def to_mm(v: int) -> float:
    return pcbnew.ToMM(v)


def V(x: float, y: float) -> pcbnew.VECTOR2I:
    return pcbnew.VECTOR2I(mm(x), mm(y))


def netcode(board: pcbnew.BOARD, name: str) -> int:
    n = board.GetNetInfo().GetNetItem(name)
    if n is None:
        raise RuntimeError(name)
    return n.GetNetCode()


def add_track(board, nc, x0, y0, x1, y1, w, layer=pcbnew.F_Cu) -> None:
    t = pcbnew.PCB_TRACK(board)
    t.SetStart(V(x0, y0))
    t.SetEnd(V(x1, y1))
    t.SetWidth(w)
    t.SetLayer(layer)
    t.SetNetCode(nc)
    board.Add(t)


def rubberband_fp(board: pcbnew.BOARD, ref: str, dx: float, dy: float, tol: float = 0.12) -> None:
    fp = board.FindFootprintByReference(ref)
    old = {
        pad.GetNumber(): (to_mm(pad.GetPosition().x), to_mm(pad.GetPosition().y)) for pad in fp.Pads()
    }
    fp.SetPosition(V(to_mm(fp.GetPosition().x) + dx, to_mm(fp.GetPosition().y) + dy))
    new = {
        pad.GetNumber(): (to_mm(pad.GetPosition().x), to_mm(pad.GetPosition().y)) for pad in fp.Pads()
    }
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            continue
        for i, pt in enumerate([t.GetStart(), t.GetEnd()]):
            x, y = to_mm(pt.x), to_mm(pt.y)
            for pn, op in old.items():
                if math.hypot(x - op[0], y - op[1]) < tol:
                    np = new[pn]
                    if i == 0:
                        t.SetStart(V(*np))
                    else:
                        t.SetEnd(V(*np))
                    break


def fix_c33(board: pcbnew.BOARD) -> str:
    c33 = board.FindFootprintByReference("C33")
    c34 = board.FindFootprintByReference("C34")
    c33.SetOrientation(pcbnew.EDA_ANGLE(-90, pcbnew.DEGREES_T))
    c33.SetPosition(V(149.0, 60.20))
    c34.SetPosition(V(152.5, 60.10))
    pad2 = None
    for pad in c33.Pads():
        if pad.GetNumber() == "2":
            pad2 = (to_mm(pad.GetPosition().x), to_mm(pad.GetPosition().y))
    nc = netcode(board, "VHF{slash}UHF-OUT")
    add_track(board, nc, 147.96, 62.335, 147.96, pad2[1], NECK)
    add_track(board, nc, 147.96, pad2[1], pad2[0], pad2[1], NECK)
    rubberband_fp(board, "L13", 0.0, -2.0)
    return f"C33 rot-90 @ (149,60.2) stub->{pad2}; C34 y=60.1; L13 dy=-2.0"


def neck_rf1(board: pcbnew.BOARD) -> str:
    n = 0
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            continue
        if t.GetNetname() != "RF1":
            continue
        if to_mm(t.GetWidth()) > 0.5:
            t.SetWidth(NECK)
            n += 1
    return f"RF1 necked {n} fat segment(s) to 0.20 mm"


def run_drc(board_path: Path, out_json: Path) -> dict:
    cmd = [
        "kicad-cli",
        "pcb",
        "drc",
        "--refill-zones",
        "--save-board",
        "--format",
        "json",
        "--output",
        str(out_json),
        str(board_path),
    ]
    subprocess.run(cmd, check=False, capture_output=True, text=True)
    return json.loads(out_json.read_text())


def summarize(drc: dict) -> dict:
    v = drc.get("violations", [])
    u = drc.get("unconnected_items", [])
    c = Counter(x.get("type") for x in v)
    return {
        "violations": len(v),
        "shorts": c.get("shorting_items", 0),
        "courtyards": c.get("courtyards_overlap", 0),
        "unconnected": len(u),
        "types": dict(c),
    }


def main() -> None:
    board = pcbnew.LoadBoard(str(PCB))
    notes = [fix_c33(board), neck_rf1(board)]
    for n in notes:
        print("FIX:", n)
    board.Save(str(PCB))
    print("running DRC...")
    drc = run_drc(PCB, WORK / "drc_nudge.json")
    s = summarize(drc)
    print(json.dumps(s, indent=2))
    for i, sh in enumerate([x for x in drc.get("violations", []) if x.get("type") == "shorting_items"]):
        print(f"SHORT {i+1}: {sh.get('description')}")
        for it in sh.get("items", []):
            print("  ", it.get("description"), it.get("pos"))
    (WORK / "nudge_summary.json").write_text(json.dumps({"notes": notes, "drc": s}, indent=2))


if __name__ == "__main__":
    main()
