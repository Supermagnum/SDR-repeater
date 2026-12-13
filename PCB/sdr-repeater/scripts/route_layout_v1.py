#!/usr/bin/env python3
"""Phase-2 layout-v1 routing for RF_50 option (b).

Stackup unchanged. Strategy:
  1. Pour GND on In1 / In4 / B.Cu (board outline) and In2 inside SH1–SH4 only.
  2. Route RF_50 first on F.Cu at class width (1.20 mm / 0.6 mm clearance),
     with board-rule escalation for pad neckdowns.
  3. Route PA_TEMP_* preferring In3 (between In2 and In4 GND).
  4. Route remaining nets; keep In1/In4 as expensive plane layers.
  5. Cut In1 copper under every RF_50 run (keepout width 2.90 mm) and stitch
     GND vias along the cut-out edge (pitch <= 3 mm).
  6. Optional KiCad zone fill when pcbnew is available.

Uses KiCad Routing Tools (not FreeRouting):
  ~/.local/share/kicad/10.0/3rdparty/plugins/com_github_drandyhaas_kicadroutingtools
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PCB = ROOT / "sdr-repeater.kicad_pcb"
PRO = ROOT / "sdr-repeater.kicad_pro"
DRU = ROOT / "sdr-repeater.kicad_dru"
PLUGIN = (
    Path.home()
    / ".local/share/kicad/10.0/3rdparty/plugins/com_github_drandyhaas_kicadroutingtools"
    / "py_router"
)
WORK = Path("/tmp/sdr-sch-check/layout_v1_option_b")
PYTHON = "/usr/bin/python3"

# Board outline (Edge.Cuts gr_rect)
BOARD = (27.4, 28.2, 187.4, 128.2)

# Würth 36907406S cans, centres from locked footprints; usable inner ≈ can − 1 mm wall
CAN_HALF = 44.37 / 2.0
CAN_INSET = 1.0
CANS = {
    "SH1": (141.07, 51.92),
    "SH2": (94.32, 51.92),
    "SH3": (95.07, 104.68),
    "SH4": (141.20, 104.68),
}

RF_KEEP_OUT_W = 2.90  # track 1.20 + 2*0.6 gap + 2*0.25 margin
STITCH_PITCH = 3.0
VIA_SIZE = 0.6
VIA_DRILL = 0.3

RF_NET_PATTERNS = [
    "RF_IN*",
    "RF_OUT",
    "RF_IN_ATT",
    "RF[12]",
    "RFC",
    "PA_[UV]HF_(IN|OUT)",
    "UHF",
    "VHF*",
    "RF-antenna",
    "/Attunators/att-rf",
    "/RFIC/rf",
    "Net-(C1-Pad2)",
    "Net-(C3-Pad2)",
    "Net-(C6-Pad2)",
    "Net-(C10-Pad2)",
    "Net-(C15-Pad2)",
    "Net-(C17-Pad2)",
    "Net-(C36-Pad2)",
    "Net-(L14-Pad2)",
    "Net-(R11-Pad2)",
    "VHF{slash}UHF-OUT",
]


def new_uuid() -> str:
    return str(uuid.uuid4())


def run(cmd: list[str], log: Path | None = None) -> int:
    print("CMD:", " ".join(cmd), flush=True)
    if log is None:
        return subprocess.call(cmd)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w") as fh:
        return subprocess.call(cmd, stdout=fh, stderr=subprocess.STDOUT)


def can_rect(cx: float, cy: float) -> tuple[float, float, float, float]:
    h = CAN_HALF - CAN_INSET
    return (cx - h, cy - h, cx + h, cy + h)


def zone_sexpr(net: str, layer: str, x0: float, y0: float, x1: float, y1: float, priority: int = 0) -> str:
    return f"""\t(zone
\t\t(net "{net}")
\t\t(net_name "{net}")
\t\t(layer "{layer}")
\t\t(uuid "{new_uuid()}")
\t\t(hatch edge 0.5)
\t\t(priority {priority})
\t\t(connect_pads
\t\t\t(clearance 0.2)
\t\t)
\t\t(min_thickness 0.2)
\t\t(filled_areas_thickness no)
\t\t(fill yes
\t\t\t(thermal_gap 0.3)
\t\t\t(thermal_bridge_width 0.3)
\t\t\t(island_removal_mode 1)
\t\t\t(island_area_min 2.0)
\t\t)
\t\t(polygon
\t\t\t(pts
\t\t\t\t(xy {x0:.4f} {y0:.4f}) (xy {x1:.4f} {y0:.4f}) (xy {x1:.4f} {y1:.4f}) (xy {x0:.4f} {y1:.4f})
\t\t\t)
\t\t)
\t)
"""


def keepout_sexpr(name: str, layer: str, pts: list[tuple[float, float]]) -> str:
    xy = " ".join(f"(xy {x:.4f} {y:.4f})" for x, y in pts)
    return f"""\t(zone
\t\t(net "GND")
\t\t(net_name "")
\t\t(layer "{layer}")
\t\t(uuid "{new_uuid()}")
\t\t(name "{name}")
\t\t(hatch edge 0.5)
\t\t(connect_pads
\t\t\t(clearance 0)
\t\t)
\t\t(min_thickness 0.1)
\t\t(filled_areas_thickness no)
\t\t(keepout
\t\t\t(tracks allowed)
\t\t\t(vias allowed)
\t\t\t(pads allowed)
\t\t\t(copperpour not_allowed)
\t\t\t(footprints allowed)
\t\t)
\t\t(fill yes)
\t\t(polygon
\t\t\t(pts
\t\t\t\t{xy}
\t\t\t)
\t\t)
\t)
"""


def via_sexpr(x: float, y: float, net: str = "GND") -> str:
    return f"""\t(via
\t\t(at {x:.4f} {y:.4f})
\t\t(size {VIA_SIZE})
\t\t(drill {VIA_DRILL})
\t\t(layers "F.Cu" "B.Cu")
\t\t(net "{net}")
\t\t(uuid "{new_uuid()}")
\t)
"""


def insert_before_close(pcb_text: str, block: str) -> str:
    """Insert S-expression block before the final closing paren of kicad_pcb."""
    idx = pcb_text.rstrip().rfind(")")
    if idx < 0:
        raise RuntimeError("malformed pcb")
    return pcb_text[:idx] + block + pcb_text[idx:]


def add_option_b_zones(pcb_path: Path) -> None:
    text = pcb_path.read_text()
    # Drop previous script zones by name markers if re-run
    text = re.sub(
        r"\n\t\(zone\n\t\t\(net \"GND\"\)\n\t\t\(net_name \"GND\"\)\n\t\t\(layer \"In[124]\.Cu\"[\s\S]*?\n\t\)\n",
        "\n",
        text,
    )
    x0, y0, x1, y1 = BOARD
    parts: list[str] = []
    for layer in ("In1.Cu", "In4.Cu", "B.Cu"):
        parts.append(zone_sexpr("GND", layer, x0, y0, x1, y1, priority=0))
    for name, (cx, cy) in CANS.items():
        rx0, ry0, rx1, ry1 = can_rect(cx, cy)
        parts.append(zone_sexpr("GND", "In2.Cu", rx0, ry0, rx1, ry1, priority=1))
    pcb_path.write_text(insert_before_close(text, "".join(parts)))
    print("added option-(b) GND zones", flush=True)


def load_rf_net_names(pro_path: Path) -> list[str]:
    data = json.loads(pro_path.read_text())
    assigns = data.get("net_settings", {}).get("netclass_assignments", {})
    names = sorted(n for n, classes in assigns.items() if "RF_50" in classes)
    return names


def route_tool(script: str, args: list[str], log: Path) -> int:
    cmd = [PYTHON, str(PLUGIN / script), *args]
    return run(cmd, log=log)


def stage_board() -> Path:
    WORK.mkdir(parents=True, exist_ok=True)
    dst = WORK / "board.kicad_pcb"
    for src, name in ((PCB, "board.kicad_pcb"), (PRO, "board.kicad_pro"), (DRU, "board.kicad_dru")):
        if src.is_file():
            shutil.copy2(src, WORK / name)
    # also copy prl if present
    prl = ROOT / "sdr-repeater.kicad_prl"
    if prl.is_file():
        shutil.copy2(prl, WORK / "board.kicad_prl")
    return dst


def step_planes(board: Path) -> Path:
    """Insert option-(b) GND pour outlines (filled later by pcbnew when available)."""
    out = WORK / "01_planes.kicad_pcb"
    shutil.copy2(board, out)
    add_option_b_zones(out)
    return out


def step_route_rf(board: Path) -> Path:
    out = WORK / "02_rf50.kicad_pcb"
    rf_nets = load_rf_net_names(WORK / "board.kicad_pro")
    args = [
        str(board),
        str(out),
        "--nets",
        *rf_nets,
        "--no-bga-zones",
        "--escalation",
        "board",
        "--track-width",
        "1.2",
        "--clearance",
        "0.6",
        "--via-size",
        "0.6",
        "--via-drill",
        "0.3",
        "--grid-step",
        "0.05",
        "--layers",
        "F.Cu",
        "In3.Cu",
        "--layer-costs",
        "1.0",
        "4.0",
        "--keep-input-copper",
        "--impedance",
        "50",
        "--impedance-declare-only",
        "--coplanar-gap",
        "0.6",
    ]
    rc = route_tool("route.py", args, WORK / "02_rf50.log")
    if rc != 0 or not out.is_file():
        raise SystemExit(f"RF_50 route failed rc={rc}")
    return out


def step_route_temp(board: Path) -> Path:
    out = WORK / "03_pa_temp.kicad_pcb"
    args = [
        str(board),
        str(out),
        "--nets",
        "PA_TEMP_*",
        "Net-(U9-AIN1)",
        "Net-(U9-AIN2)",
        "--no-bga-zones",
        "--escalation",
        "board",
        "--track-width",
        "0.2",
        "--clearance",
        "0.15",
        "--via-size",
        "0.6",
        "--via-drill",
        "0.3",
        "--grid-step",
        "0.05",
        "--layers",
        "F.Cu",
        "In3.Cu",
        "In2.Cu",
        "--layer-costs",
        "1.5",
        "1.0",
        "3.0",
        "--keep-input-copper",
    ]
    rc = route_tool("route.py", args, WORK / "03_pa_temp.log")
    if rc != 0 or not out.is_file():
        print("PA_TEMP route soft-fail; continuing with prior board", flush=True)
        shutil.copy2(board, out)
    return out


def step_route_rest(board: Path) -> Path:
    out = WORK / "04_rest.kicad_pcb"
    args = [
        str(board),
        str(out),
        "--nets",
        "*",
        "--no-bga-zones",
        "--escalation",
        "board",
        "--track-width",
        "0.2",
        "--clearance",
        "0.1",
        "--via-size",
        "0.6",
        "--via-drill",
        "0.3",
        "--grid-step",
        "0.05",
        "--power-nets",
        "GN[D/]",
        "+3V[3/]",
        "+5[V/]",
        "+12V_P[A/]",
        "+1V[8/]",
        "VR_PA",
        "--power-nets-widths",
        "0.3",
        "0.4",
        "0.65",
        "0.65",
        "0.3",
        "0.65",
        "--layers",
        "F.Cu",
        "In1.Cu",
        "In2.Cu",
        "In3.Cu",
        "In4.Cu",
        "B.Cu",
        # Prefer F/In2/In3; keep In1/In4 as planes (high cost); B for escapes
        "--layer-costs",
        "1.0",
        "5.0",
        "1.2",
        "1.0",
        "5.0",
        "2.0",
        "--keep-input-copper",
    ]
    rc = route_tool("route.py", args, WORK / "04_rest.log")
    if rc != 0 or not out.is_file():
        raise SystemExit(f"rest route failed rc={rc}")
    return out


def oriented_rect(x0: float, y0: float, x1: float, y1: float, half_w: float) -> list[tuple[float, float]]:
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length < 1e-9:
        return [
            (x0 - half_w, y0 - half_w),
            (x0 + half_w, y0 - half_w),
            (x0 + half_w, y0 + half_w),
            (x0 - half_w, y0 + half_w),
        ]
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    return [
        (x0 + nx * half_w - ux * 0.05, y0 + ny * half_w - uy * 0.05),
        (x0 - nx * half_w - ux * 0.05, y0 - ny * half_w - uy * 0.05),
        (x1 - nx * half_w + ux * 0.05, y1 - ny * half_w + uy * 0.05),
        (x1 + nx * half_w + ux * 0.05, y1 + ny * half_w + uy * 0.05),
    ]


def stitch_points(x0: float, y0: float, x1: float, y1: float, half_w: float) -> list[tuple[float, float]]:
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return []
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    n = max(1, int(math.ceil(length / STITCH_PITCH)))
    pts: list[tuple[float, float]] = []
    for i in range(n + 1):
        t = i / n
        cx = x0 + ux * length * t
        cy = y0 + uy * length * t
        # both sides of the cut-out
        pts.append((cx + nx * half_w, cy + ny * half_w))
        pts.append((cx - nx * half_w, cy - ny * half_w))
    return pts


def step_in1_cutouts_and_stitch(board: Path) -> Path:
    out = WORK / "05_option_b_rf_cut.kicad_pcb"
    text = board.read_text()
    rf_nets = set(load_rf_net_names(WORK / "board.kicad_pro"))
    # Match segments: (segment (start x y) (end x y) ... (layer "F.Cu") ... (net "NAME")
    seg_re = re.compile(
        r'\(segment\s+'
        r'\(start ([-\d.]+) ([-\d.]+)\)\s+'
        r'\(end ([-\d.]+) ([-\d.]+)\)\s+'
        r'\(width [-\d.]+\)\s+'
        r'\(layer "F\.Cu"\)\s+'
        r'\(net "([^"]+)"\)',
        re.M,
    )
    keepouts: list[str] = []
    vias: list[str] = []
    seen_via: set[tuple[float, float]] = set()
    half = RF_KEEP_OUT_W / 2.0
    count = 0
    for m in seg_re.finditer(text):
        net = m.group(5)
        if net not in rf_nets:
            continue
        x0, y0, x1, y1 = map(float, m.groups()[:4])
        pts = oriented_rect(x0, y0, x1, y1, half)
        keepouts.append(keepout_sexpr(f"RF50_IN1_CUT_{count}", "In1.Cu", pts))
        count += 1
        for sx, sy in stitch_points(x0, y0, x1, y1, half):
            key = (round(sx, 2), round(sy, 2))
            if key in seen_via:
                continue
            # stay on board
            if not (BOARD[0] + 1 <= sx <= BOARD[2] - 1 and BOARD[1] + 1 <= sy <= BOARD[3] - 1):
                continue
            seen_via.add(key)
            vias.append(via_sexpr(sx, sy))
    block = "".join(keepouts) + "".join(vias)
    out.write_text(insert_before_close(text, block))
    print(f"In1 RF_50 keepouts={count} stitch_vias={len(vias)}", flush=True)
    return out


def try_zone_fill(board: Path) -> Path:
    out = WORK / "06_filled.kicad_pcb"
    filler = PLUGIN / "kicad_exact_fill.py"
    if not filler.is_file():
        shutil.copy2(board, out)
        return out
    # Prefer library helper if callable as module; else copy through.
    try:
        sys.path.insert(0, str(PLUGIN))
        from kicad_exact_fill import write_filled_board  # type: ignore

        st = write_filled_board(str(board), str(out), verbose=True, project_from=str(board))
        print("zone fill:", st, flush=True)
        if out.is_file():
            return out
    except Exception as exc:  # noqa: BLE001
        print("zone fill skipped:", exc, flush=True)
    shutil.copy2(board, out)
    return out


def install(board: Path) -> None:
    bak = ROOT / "sdr-repeater.kicad_pcb.bak-pre-route"
    if not bak.is_file():
        shutil.copy2(PCB, bak)
        print("wrote", bak)
    shutil.copy2(board, PCB)
    # Keep project rules / custom DRC from the pre-route originals.
    # Router steps may rewrite Default clearance floors into sibling .kicad_pro.
    for src, dst in (
        (WORK / "board.kicad_pro", PRO),
        (WORK / "board.kicad_dru", DRU),
    ):
        if src.is_file():
            shutil.copy2(src, dst)
    print("installed", PCB, "(kept original .kicad_pro/.kicad_dru)")


def main() -> int:
    if not (PLUGIN / "route.py").is_file():
        print("missing KiCad Routing Tools at", PLUGIN, file=sys.stderr)
        return 1
    board = stage_board()
    board = step_planes(board)
    board = step_route_rf(board)
    board = step_route_temp(board)
    board = step_route_rest(board)
    board = step_in1_cutouts_and_stitch(board)
    board = try_zone_fill(board)
    install(board)
    summary = {
        "work": str(WORK),
        "installed": str(PCB),
        "option": "b",
        "rf_keepout_mm": RF_KEEP_OUT_W,
        "stitch_pitch_mm": STITCH_PITCH,
    }
    (WORK / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
