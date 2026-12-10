#!/usr/bin/env python3
"""Inventory vendor Touchstone / SPICE under PCB/analysis/models/vendor/."""
from __future__ import annotations

from pathlib import Path
import json
import skrf as rf
from common import MODELS, RESULTS, dump_json, ensure_dirs

VENDOR = MODELS / "vendor"


def describe_touchstone(path: Path) -> dict:
    n = rf.Network(str(path))
    return {
        "file": str(path.relative_to(MODELS)),
        "nports": n.nports,
        "f_min_Hz": float(n.f[0]),
        "f_max_Hz": float(n.f[-1]),
        "npoints": int(n.f.size),
        "z0": [complex(z).real for z in (n.z0[0] if n.z0.ndim else [n.z0])],
        "name": n.name,
    }


def main() -> None:
    ensure_dirs()
    items = []
    for p in sorted(VENDOR.rglob("*")):
        if p.suffix.lower() in {".s1p", ".s2p", ".s3p", ".s4p", ".snp"}:
            try:
                items.append(describe_touchstone(p))
            except Exception as e:
                items.append({"file": str(p), "error": str(e)})

    mapping = {
        "LFCN-490+_Unit1.s2p": {"refs": ["FL1"], "role": "UHF low-pass filter"},
        "LFCN-490+_Unit2.s2p": {"refs": ["FL1"], "role": "UHF LPF alternate unit"},
        "RDC-20-52-10W+.s4p": {
            "refs": ["U2"],
            "role": "Directional coupler P1=IN P2=OUT P3=CPL_FWD P4=CPL_REV",
        },
        "S_pe42820_20130626_new_25C_3.400V_3.100V_0.000V_RF1__SN4_A.s3p": {
            "refs": ["U3", "U4"],
            "role": "PE42820 RF1 ON; P1=RFC P2=RF1 P3=RF2",
        },
        "S_pe42820_20130626_new_25C_3.400V_3.100V_0.000V_RF2__SN4_A.s3p": {
            "refs": ["U3", "U4"],
            "role": "PE42820 RF2 ON; P1=RFC P2=RF1 P3=RF2",
        },
        "D315_v7.TXT": {"refs": ["D1", "D2"], "role": "BAT15 chip SPICE"},
        "SOD323.txt": {"refs": ["D1", "D2"], "role": "BAT15 package parasitics"},
    }
    missing = [
        {"part": "PE4312", "refs": ["U6", "U7"], "note": "Datasheet in docs/pe4312ds.pdf; official Touchstone still absent"},
        {"part": "VHF L5-L7 / C15-C21", "refs": ["L5", "L6", "L7", "C15", "C16", "C17", "C18", "C19", "C20", "C21"], "note": "No MPN / no S-params"},
        {"part": "PA match L3/L4/C*", "refs": ["L3", "L4", "C6", "C7", "C10", "C12", "C13", "C14"], "note": "MPN present for some; no vendor S-params downloaded"},
        {"part": "GRF5604", "refs": ["U1"], "note": "No large-signal S-params used; treated as power source"},
    ]
    out = {
        "vendor_root": str(VENDOR),
        "docs_zip": ["docs/LFCN-490+_S2P.zip", "docs/pe42820_s-parameters.zip"],
        "fetched_extra": ["RDC-20-52-10W+_S4P.zip (Mini-Circuits, not previously in docs/)", "BAT15_03w_spice_spar.zip (Infineon)"],
        "touchstone": items,
        "file_to_ref": mapping,
        "still_missing_vendor_models": missing,
        "superseded_approx": [str(p) for p in (MODELS / "superseded").glob("*")] if (MODELS / "superseded").exists() else [],
    }
    dump_json(RESULTS / "model_inventory.json", out)
    print(json.dumps({k: out[k] for k in ("docs_zip", "fetched_extra", "still_missing_vendor_models")}, indent=2, default=str))
    print("touchstone files:", len(items))


if __name__ == "__main__":
    main()
