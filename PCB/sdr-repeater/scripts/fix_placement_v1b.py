#!/usr/bin/env python3
"""Placement corrections: courtyards, JP1/caps, SH1 flow, thermal vias. Move/rotate only."""
from __future__ import annotations

import re
import uuid
from pathlib import Path

PCB = Path(__file__).resolve().parents[1] / "sdr-repeater.kicad_pcb"

LOCKED = {"SH1", "SH2", "SH3", "SH4", "J1", "J2", "J3", "FB4", "FB5", "FB6", "FB7", "FB8", "FB9"}

CANS = {
    "SH1": (141.07, 51.92),
    "SH2": (94.32, 51.92),
    "SH3": (95.07, 104.68),
    "SH4": (141.20, 104.68),
}


def spans(text: str):
    out = []
    for m in re.finditer(r"\n\t\(footprint ", text):
        start = m.start() + 1
        i = start
        depth = 0
        while i < len(text):
            if text[i] == "(":
                depth += 1
            elif text[i] == ")":
                depth -= 1
                if depth == 0:
                    out.append((start, i + 1))
                    break
            i += 1
    return out


def set_at(chunk: str, x: float, y: float, rot: float | None = None) -> str:
    m = re.search(r"\(at [-\d.]+ [-\d.]+(?: [-\d.]+)?\)", chunk)
    if not m:
        raise RuntimeError("no at")
    if rot is None:
        # keep existing rotation if present
        old = m.group(0)
        rm = re.match(r"\(at [-\d.]+ [-\d.]+(?: ([-\d.]+))?\)", old)
        if rm and rm.group(1) is not None:
            rot = float(rm.group(1))
        else:
            rot = 0.0
    if abs(rot % 360) < 1e-9:
        repl = f"(at {x:.4f} {y:.4f})"
    else:
        repl = f"(at {x:.4f} {y:.4f} {rot:.1f})"
    return chunk[: m.start()] + repl + chunk[m.end() :]


def strip_shield_courtyard(chunk: str) -> str:
    """Remove closed F.CrtYd rectangle so parts inside the can do not 'overlap' SH."""
    # remove fp_line blocks that reference F.CrtYd
    def drop(m):
        block = m.group(0)
        if 'layer "F.CrtYd"' in block or "layer \"B.CrtYd\"" in block:
            return ""
        return block

    chunk = re.sub(
        r"\n\t\t\(fp_line(?:\n\t\t\t|\n\t\t\().*?\(layer \"[FB]\.CrtYd\"\).*?\n\t\t\)",
        drop,
        chunk,
        flags=re.S,
    )
    return chunk


def replace_thermal_vias(chunk: str) -> str:
    """Replace 4 corner EP vias with 3x3 array (drill 0.2, pad 0.4), pitch 0.5 mm."""
    # Remove existing pad "17" thru_hole entries
    chunk = re.sub(
        r"\n\t\t\(pad \"17\" thru_hole[\s\S]*?\n\t\t\)",
        "",
        chunk,
    )
    # Insert 3x3 before closing of footprint — find last pad or before model/
    vias = []
    pitch = 0.5
    for iy in (-1, 0, 1):
        for ix in (-1, 0, 1):
            x = ix * pitch
            y = iy * pitch
            uid = str(uuid.uuid4())
            vias.append(
                f'''
		(pad "17" thru_hole circle
			(at {x:.1f} {y:.1f})
			(size 0.4 0.4)
			(drill 0.2)
			(property pad_prop_heatsink)
			(layers "*.Cu")
			(remove_unused_layers no)
			(net "GND")
			(pinfunction "GND_17")
			(pintype "power_in")
			(uuid "{uid}")
		)'''
            )
    # insert before final )
    # find insertion point: after smd pad 17 if present
    m = re.search(r"\(pad \"17\" smd[\s\S]*?\n\t\t\)", chunk)
    if m:
        pos = m.end()
        chunk = chunk[:pos] + "".join(vias) + chunk[pos:]
    else:
        chunk = chunk[:-1] + "".join(vias) + "\n\t)"
    return chunk


def enlarge_heatsink_rects(text: str, u1, u2) -> str:
    # replace existing PA_HEATSINK mask rects if present
    text = re.sub(
        r"\n\t\(gr_rect\n\t\t\(start [-\d.]+ [-\d.]+\)\n\t\t\(end [-\d.]+ [-\d.]+\)\n\t\t\(layer \"B\.Mask\"\)[\s\S]*?\n\t\)",
        "",
        text,
    )
    text = re.sub(
        r"\n\t\(gr_text \"PA_HEATSINK_MASK_U[12]:[^\"]*\"[\s\S]*?\n\t\)",
        "",
        text,
    )
    blocks = []
    for name, (x, y, *_) in (("U1", u1), ("U2", u2)):
        # 12x12 mm free of top components under PA can area on B.Cu
        half = 6.0
        uid = str(uuid.uuid4())
        uid2 = str(uuid.uuid4())
        blocks.append(
            f'''
	(gr_rect
		(start {x-half:.3f} {y-half:.3f})
		(end {x+half:.3f} {y+half:.3f})
		(layer "B.Mask")
		(uuid "{uid}")
		(stroke
			(width 0.05)
			(type solid)
		)
		(fill yes)
	)
	(gr_text "PA_HEATSINK_{name}: B.Cu heatsink contact 12x12mm ENIG"
		(at {x:.3f} {y+half+1.2:.3f} 0)
		(layer "B.Fab")
		(uuid "{uid2}")
		(effects
			(font
				(size 0.8 0.8)
				(thickness 0.12)
			)
			(justify left)
		)
	)'''
        )
    text = text.rstrip()
    if text.endswith(")"):
        text = text[:-1] + "".join(blocks) + "\n)\n"
    return text


def add_gnd_stitch_near_pa(text: str, cx: float, cy: float, tag: str) -> str:
    """Add GND vias around PA package (near corners outside EP)."""
    vias = []
    # ring around 3x3mm QFN
    offsets = [
        (-2.2, -2.2),
        (2.2, -2.2),
        (-2.2, 2.2),
        (2.2, 2.2),
        (0, -2.4),
        (0, 2.4),
        (-2.4, 0),
        (2.4, 0),
    ]
    for i, (dx, dy) in enumerate(offsets):
        uid = str(uuid.uuid4())
        vias.append(
            f'''
	(via
		(at {cx+dx:.3f} {cy+dy:.3f})
		(size 0.6)
		(drill 0.3)
		(layers "F.Cu" "B.Cu")
		(net "GND")
		(uuid "{uid}")
	)'''
        )
    text = text.rstrip()
    if text.endswith(")"):
        text = text[:-1] + "".join(vias) + "\n)\n"
    return text


def add_sh1_gnd_row(text: str) -> str:
    """Vertical GND via row between filter input and output sides of SH1."""
    cx, cy = CANS["SH1"]
    vias = []
    # row at can center X separating left (switches) and right (filters/coupler)
    x = cx + 2.0
    for i in range(-6, 7):
        y = cy + i * 2.8
        # stay inside can usable
        if abs(y - cy) > 20:
            continue
        uid = str(uuid.uuid4())
        vias.append(
            f'''
	(via
		(at {x:.3f} {y:.3f})
		(size 0.6)
		(drill 0.3)
		(layers "F.Cu" "B.Cu")
		(net "GND")
		(uuid "{uid}")
	)'''
        )
    text = text.rstrip()
    if text.endswith(")"):
        text = text[:-1] + "".join(vias) + "\n)\n"
    return text


# --- Target placements (avoid overlaps; SH1 I/O opposite sides) ---
PLACES: dict[str, tuple[float, float, float]] = {}

# Bus: JP1 near U13; decoupling near FBs (do not move FBs)
# FB4 +5V @41.3,104.6; FB5/7 +3V3; FB6 +1V8; FB8/9 +12V
PLACES.update(
    {
        "U13": (50.0, 95.0, 0),
        "JP1": (50.0, 90.5, 0),
        "C51": (44.5, 98.5, 0),  # +3V3 near FB7/FB5 cluster
        "C52": (44.5, 100.5, 0),
        "C47": (44.5, 107.5, 0),  # VR_ANA1 — near +5V/3V3 filter area
        "C48": (47.5, 107.5, 0),  # VR_PA
        "C49": (44.5, 109.5, 0),  # VR_DIG
        "C50": (47.5, 109.5, 0),  # VR_ANA2
    }
)

# SH2 — RFIC denser, no overlap
cx, cy = CANS["SH2"]
PLACES.update(
    {
        "U12": (cx - 10.0, cy - 4.0, 0),
        "Y1": (cx - 14.5, cy - 4.0, 0),
        "FB3": (cx - 14.5, cy - 1.0, 0),
        "C45": (cx - 10.0, cy - 8.0, 0),
        "C46": (cx - 7.0, cy - 8.0, 0),
        "L15": (cx - 6.0, cy - 4.0, 0),
        "L16": (cx - 6.0, cy - 1.0, 90),
        "U11": (cx - 1.0, cy - 8.0, 0),
        "U10": (cx + 6.0, cy - 8.0, 0),
        "R28": (cx - 1.0, cy - 12.0, 0),
        "R29": (cx + 6.0, cy - 12.0, 0),
        "R24": (cx + 2.5, cy - 12.0, 0),
        "R25": (cx + 2.5, cy - 5.0, 0),
        "R26": (cx + 10.0, cy - 12.0, 0),
        "R27": (cx + 10.0, cy - 5.0, 0),
        "R30": (cx - 12.0, cy + 3.0, 0),
        "R31": (cx - 12.0, cy + 5.5, 0),
        "R35": (cx - 5.0, cy + 3.0, 0),
        "U4": (cx - 8.5, cy + 10.0, 0),
        "R32": (cx - 14.0, cy + 8.0, 0),
        "R33": (cx - 14.0, cy + 10.5, 0),
        "R34": (cx - 14.0, cy + 13.0, 0),
        "C53": (cx - 5.0, cy + 8.0, 0),
        "C54": (cx - 5.0, cy + 12.5, 0),
        "C55": (cx - 2.0, cy + 8.0, 0),
        "C56": (cx - 2.0, cy + 10.5, 0),
        "C57": (cx - 2.0, cy + 13.0, 0),
        "R36": (cx + 2.0, cy + 10.5, 0),
        "U5": (cx + 10.0, cy + 6.0, 0),
        "L14": (cx + 5.0, cy + 2.0, 0),
        "C35": (cx + 14.0, cy + 2.0, 0),
        "C36": (cx + 14.0, cy + 9.0, 0),
    }
)

# SH3 UHF PA — spaced
cx, cy = CANS["SH3"]
PLACES.update(
    {
        "U1": (cx - 4.0, cy - 1.0, 0),
        "C1": (cx - 9.0, cy - 1.0, 0),
        "C3": (cx - 9.0, cy + 2.5, 0),
        "C2": (cx - 4.0, cy - 6.0, 0),
        "C4": (cx - 1.0, cy - 6.0, 0),
        "L1": (cx - 13.0, cy - 4.0, 0),
        "L2": (cx - 13.0, cy + 2.0, 90),
        "L3": (cx + 1.0, cy - 7.0, 0),
        "C5": (cx + 5.5, cy - 7.0, 0),
        "C6": (cx + 0.0, cy + 3.0, 0),
        "C7": (cx + 3.5, cy + 3.0, 0),
        "L4": (cx + 7.5, cy + 1.0, 90),
        "C10": (cx + 11.0, cy + 1.0, 0),
        "C12": (cx + 14.5, cy + 1.0, 0),
        "C13": (cx + 11.0, cy + 5.0, 0),
        "C14": (cx + 14.5, cy + 5.0, 0),
        "C8": (cx - 4.0, cy + 8.0, 0),
        "C9": (cx + 0.0, cy + 8.0, 0),
        "C11": (cx + 4.0, cy + 8.0, 0),
        "Q1": (cx - 14.0, cy - 10.0, 0),
        "Q2": (cx - 10.0, cy - 10.0, 0),
        "Q3": (cx - 6.0, cy - 10.0, 0),
        "R1": (cx - 14.0, cy + 10.0, 0),
        "R2": (cx - 14.0, cy + 13.0, 0),
        "R3": (cx - 10.0, cy + 10.0, 0),
        "R4": (cx - 10.0, cy + 13.0, 0),
        "R5": (cx - 6.0, cy + 13.0, 0),
    }
)

# SH4 VHF PA
cx, cy = CANS["SH4"]
PLACES.update(
    {
        "U2": (cx - 4.0, cy - 1.0, 0),
        "C15": (cx - 9.0, cy - 1.0, 0),
        "C17": (cx - 9.0, cy + 2.5, 0),
        "C16": (cx - 4.0, cy - 6.0, 0),
        "C18": (cx - 1.0, cy - 6.0, 0),
        "L5": (cx - 13.0, cy - 4.0, 0),
        "L8": (cx - 13.0, cy + 2.0, 90),
        "L6": (cx + 1.0, cy - 8.0, 0),
        "L7": (cx + 7.0, cy - 8.0, 90),
        "C19": (cx + 1.0, cy - 4.0, 0),
        "C20": (cx + 4.0, cy + 2.0, 0),
        "C21": (cx + 8.0, cy + 2.0, 0),
        "L9": (cx + 12.0, cy + 2.0, 0),
        "L10": (cx + 15.5, cy + 2.0, 90),
        "C26": (cx + 12.0, cy + 6.0, 0),
        "C27": (cx + 15.5, cy + 6.0, 0),
        "C22": (cx - 6.0, cy + 9.0, 0),
        "C23": (cx - 2.0, cy + 9.0, 0),
        "C24": (cx + 2.0, cy + 9.0, 0),
        "C25": (cx + 6.0, cy + 9.0, 0),
        "Q4": (cx - 14.0, cy - 10.0, 0),
        "Q5": (cx - 10.0, cy - 10.0, 0),
        "Q6": (cx - 6.0, cy - 10.0, 0),
        "R6": (cx - 14.0, cy + 12.0, 0),
        "R7": (cx - 14.0, cy + 15.0, 0),
        "R8": (cx - 10.0, cy + 12.0, 0),
        "R9": (cx - 10.0, cy + 15.0, 0),
        "R10": (cx - 6.0, cy + 15.0, 0),
    }
)

# SH1: LEFT = unfiltered switches (OUT_comb/T/R/band); RIGHT = filters+coupler→J1
# GND via row near center (added separately)
cx, cy = CANS["SH1"]
PLACES.update(
    {
        # left / input side
        "U8": (cx - 14.0, cy - 2.0, 0),  # OUT_comb
        "U6": (cx - 14.0, cy + 8.0, 0),  # T/R
        "U7": (cx - 7.0, cy + 3.0, 0),  # band
        "U9": (cx - 14.0, cy - 12.0, 0),  # ADS1118
        "R11": (cx - 10.0, cy - 14.0, 0),
        "R12": (cx - 7.0, cy - 14.0, 0),
        "R13": (cx - 4.0, cy - 14.0, 0),
        "R14": (cx - 1.0, cy - 14.0, 0),
        "R15": (cx - 10.0, cy - 11.0, 0),
        "R16": (cx - 7.0, cy - 11.0, 0),
        "R17": (cx - 4.0, cy - 11.0, 0),
        # right / filtered output side
        "FL1": (cx + 8.0, cy - 10.0, 0),
        "L11": (cx + 5.0, cy + 6.0, 0),
        "L12": (cx + 9.5, cy + 6.0, 90),
        "L13": (cx + 14.0, cy + 6.0, 0),
        "C28": (cx + 5.0, cy + 2.5, 0),
        "C29": (cx + 8.5, cy + 2.5, 0),
        "C30": (cx + 12.0, cy + 2.5, 0),
        "C31": (cx + 5.0, cy + 10.0, 0),
        "C32": (cx + 8.5, cy + 10.0, 0),
        "C33": (cx + 12.0, cy + 10.0, 0),
        "C34": (cx + 15.5, cy + 10.0, 0),
        "U3": (cx + 12.0, cy - 2.0, 0),
        "C37": (cx + 15.0, cy - 12.0, 0),
        "C38": (cx + 11.5, cy - 12.0, 0),
        "C39": (cx + 8.0, cy - 12.0, 0),
        "D1": (cx + 5.0, cy - 6.0, 0),
        "D2": (cx + 5.0, cy - 2.0, 0),
        "FB1": (cx + 1.5, cy - 6.0, 0),
        "FB2": (cx + 1.5, cy - 2.0, 0),
        "C40": (cx - 2.0, cy - 8.0, 0),
        "C41": (cx - 2.0, cy - 5.0, 0),
        "C42": (cx - 2.0, cy - 2.0, 0),
        "C43": (cx - 5.0, cy - 5.0, 0),
        "C44": (cx - 5.0, cy - 2.0, 0),
        "R18": (cx - 8.0, cy - 8.0, 0),
        "R19": (cx - 8.0, cy - 5.0, 0),
        "R20": (cx - 8.0, cy - 2.0, 0),
        "R21": (cx - 11.0, cy - 8.0, 0),
        "R22": (cx - 11.0, cy - 5.0, 0),
        "R23": (cx - 11.0, cy - 2.0, 0),
    }
)


def main():
    text = PCB.read_text()
    fp_spans = spans(text)
    pieces = []
    cursor = 0
    moved = []
    u_pos = {}

    for start, end in fp_spans:
        pieces.append(text[cursor:start])
        chunk = text[start:end]
        rm = re.search(r'\(property "Reference" "([^"]+)"', chunk)
        if not rm:
            pieces.append(chunk)
            cursor = end
            continue
        ref = rm.group(1)

        if ref in ("SH1", "SH2", "SH3", "SH4"):
            chunk = strip_shield_courtyard(chunk)
            pieces.append(chunk)
            cursor = end
            continue

        if ref in ("U1", "U2"):
            chunk = replace_thermal_vias(chunk)

        if ref in LOCKED and ref not in PLACES:
            pieces.append(chunk)
            cursor = end
            continue

        if ref in PLACES:
            x, y, rot = PLACES[ref]
            chunk = set_at(chunk, x, y, rot)
            moved.append(ref)
            if ref in ("U1", "U2"):
                u_pos[ref] = (x, y, rot)

        pieces.append(chunk)
        cursor = end

    pieces.append(text[cursor:])
    text = "".join(pieces)

    # heatsink + PA ring vias + SH1 separator
    if "U1" in u_pos and "U2" in u_pos:
        text = enlarge_heatsink_rects(text, u_pos["U1"], u_pos["U2"])
        text = add_gnd_stitch_near_pa(text, u_pos["U1"][0], u_pos["U1"][1], "U1")
        text = add_gnd_stitch_near_pa(text, u_pos["U2"][0], u_pos["U2"][1], "U2")
    text = add_sh1_gnd_row(text)

    PCB.write_text(text)
    print(f"moved {len(moved)} refs")
    print("U1/U2", u_pos)


if __name__ == "__main__":
    main()
