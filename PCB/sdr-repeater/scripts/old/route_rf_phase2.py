#!/usr/bin/env python3
"""Deliberate RF routing for layout-v1 using KiCad Routing Tools (not FreeRouting).

1) PA_MATCH nets at 0.72 mm (short in-can geometry)
2) RF_50 nets at 1.20 mm with 0.60 mm clearance / coplanar gap
3) Optionally finish remaining nets via autoroute.py --finish

Uses --keep-input-copper; does not move footprints.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

PCB_DIR = Path(__file__).resolve().parents[1]
PCB = PCB_DIR / "sdr-repeater.kicad_pcb"
PLUGIN = (
    Path.home()
    / ".local/share/kicad/10.0/3rdparty/plugins/com_github_drandyhaas_kicadroutingtools"
)
ROUTE = PLUGIN / "py_router" / "route.py"
AUTOROUTE = PLUGIN / "py_router" / "autoroute.py"
PYTHON = "/usr/bin/python3"
WORK = Path("/tmp/sdr-sch-check/rf-phase2")

PA_MATCH_NETS = [
    "Net-(C1-Pad2)",
    "Net-(C3-Pad2)",
    "Net-(C6-Pad2)",
    "Net-(C10-Pad2)",
    "Net-(C15-Pad2)",
    "Net-(C17-Pad2)",
    "Net-(C20-Pad2)",
    "Net-(C24-Pad2)",
    "Net-(C26-Pad2)",
    "Net-(L6-Pad2)",
]

RF50_NETS = [
    "RF_IN",
    "RF_OUT",
    "RF_IN_ATT",
    "RF1",
    "RF2",
    "RFC",
    "PA_UHF_IN",
    "PA_UHF_OUT",
    "PA_VHF_IN",
    "PA_VHF_OUT",
    "UHF",
    "VHF",
    "VHF/UHF-OUT",
    "RF-antenna",
    "/RFIC/rf",
    "/Attunators/att-rf",
    "Net-(L14-Pad2)",
    "Net-(R11-Pad2)",
    "Net-(C36-Pad2)",
]


def run(cmd: list[str]) -> int:
    print("CMD:", " ".join(cmd), flush=True)
    return subprocess.call(cmd)


def install_board(src: Path) -> None:
    shutil.copy2(src, PCB)
    for suf in (".kicad_pro", ".kicad_prl", ".kicad_dru"):
        side = src.with_suffix(suf)
        if side.is_file():
            # Never overwrite project DRU/pro with router-narrowed copies for dru;
            # pro may carry router floors — keep our edited pro/dru unless missing.
            dst = PCB.with_suffix(suf)
            if suf == ".kicad_dru":
                continue
            if suf == ".kicad_pro":
                # Keep board-side DRC floor writes from router but preserve classes:
                # copy only if we explicitly want; skip to retain option-(b) classes.
                continue
            shutil.copy2(side, dst)
    print("installed", PCB, flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=("pa", "rf50", "finish", "all"), default="all")
    ap.add_argument("--install", action="store_true", help="copy result into project PCB")
    args = ap.parse_args()

    if not ROUTE.is_file():
        print("missing", ROUTE, file=sys.stderr)
        return 1

    WORK.mkdir(parents=True, exist_ok=True)
    # Snapshot project board + current dru/pro into work dir
    inp = WORK / "input.kicad_pcb"
    shutil.copy2(PCB, inp)
    for suf in (".kicad_pro", ".kicad_prl", ".kicad_dru"):
        src = PCB.with_suffix(suf)
        if src.is_file():
            shutil.copy2(src, inp.with_suffix(suf))

    cur = inp
    stages: list[tuple[str, list[str]]] = []

    if args.stage in ("pa", "all"):
        out = WORK / "step_pa_match.kicad_pcb"
        # Positionals: input, output, then net names. Avoid --nets/--rip nargs='+'
        # swallowing following flags or paths.
        cmd = [
            PYTHON,
            str(ROUTE),
            str(cur),
            str(out),
            *PA_MATCH_NETS,
            "--keep-input-copper",
            "--force-reroute",
            "--write-fill",
            "--layers",
            "F.Cu",
            "--track-width",
            "0.72",
            "--clearance",
            "0.60",
            "--neckdown-length",
            "1.5",
            "--rip-existing-nets",
            "Net-(C*-Pad2)",
            "Net-(L6-Pad2)",
        ]
        stages.append(("pa_match", cmd))
        cur_after_pa = out
    else:
        cur_after_pa = cur

    if args.stage in ("rf50", "all"):
        out = WORK / "step_rf50.kicad_pcb"
        src = cur_after_pa if args.stage == "all" else cur
        # coplanar GND pour nets for option (b)
        cmd = [
            PYTHON,
            str(ROUTE),
            str(src),
            str(out),
            *RF50_NETS,
            "--keep-input-copper",
            "--force-reroute",
            "--write-fill",
            "--layers",
            "F.Cu",
            "--track-width",
            "1.20",
            "--clearance",
            "0.60",
            "--coplanar-gap",
            "0.6",
            "--coplanar-nets",
            "GND",
            "--neckdown-length",
            "2.5",
            "--rip-existing-nets",
            "RF*",
            "PA_*",
            "UHF",
            "VHF*",
            "/RFIC/rf",
            "/Attunators/att-rf",
            "Net-(L14-Pad2)",
            "Net-(R11-Pad2)",
            "Net-(C36-Pad2)",
        ]
        stages.append(("rf50", cmd))
        cur_after_rf = out
    else:
        cur_after_rf = cur_after_pa

    if args.stage in ("finish", "all"):
        out = WORK / "step_finish.kicad_pcb"
        src = cur_after_rf if args.stage == "all" else cur
        cmd = [
            PYTHON,
            str(AUTOROUTE),
            "--finish",
            "--keep-placement",
            "--board-rules",
            "--write-fill",
            "--effort-factor",
            "3",
            str(src),
            str(out),
        ]
        stages.append(("finish", cmd))
        final = out
    else:
        final = cur_after_rf if args.stage == "rf50" else cur_after_pa

    for name, cmd in stages:
        print(f"\n=== STAGE {name} ===", flush=True)
        rc = run(cmd)
        if rc != 0:
            print(f"stage {name} failed rc={rc}", file=sys.stderr)
            return rc
        # Ensure dru stays option-(b) beside each step output
        dru_src = PCB.with_suffix(".kicad_dru")
        out_pcb = Path(cmd[-1])
        if dru_src.is_file() and out_pcb.is_file():
            shutil.copy2(dru_src, out_pcb.with_suffix(".kicad_dru"))

    if args.install and final.is_file():
        install_board(final)
    else:
        print("result:", final)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
