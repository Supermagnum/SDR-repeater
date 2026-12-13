#!/usr/bin/env python3
"""Phase-1 placement for layout-v1. Moves/rotates footprints only; keeps UUID/path."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

PCB = Path(__file__).resolve().parents[1] / "sdr-repeater.kicad_pcb"
LOCKED_REFS = {"SH1", "SH2", "SH3", "SH4", "J1", "J2", "J3"}

CANS = {
    "SH1": (141.07, 51.92),
    "SH2": (94.32, 51.92),
    "SH3": (95.07, 104.68),
    "SH4": (141.20, 104.68),
}

PLACES: dict[str, tuple[float, float, float]] = {}

cx, cy = CANS["SH2"]
PLACES.update(
    {
        "U12": (cx - 8.0, cy - 6.0, 0),
        "Y1": (cx - 12.5, cy - 6.0, 0),
        "FB3": (cx - 12.5, cy - 3.0, 0),
        "C45": (cx - 5.0, cy - 8.5, 0),
        "C46": (cx - 5.0, cy - 3.5, 0),
        "L15": (cx - 2.0, cy - 6.0, 0),
        "L16": (cx - 2.0, cy - 3.5, 90),
        "U10": (cx + 2.0, cy - 8.0, 0),
        "U11": (cx + 8.0, cy - 8.0, 0),
        "R24": (cx + 5.0, cy - 11.0, 0),
        "R25": (cx + 5.0, cy - 5.0, 0),
        "R26": (cx + 11.0, cy - 11.0, 0),
        "R27": (cx + 11.0, cy - 5.0, 0),
        "R28": (cx + 2.0, cy - 11.5, 0),
        "R29": (cx + 8.0, cy - 11.5, 0),
        "R30": (cx - 8.0, cy + 2.0, 0),
        "R31": (cx - 8.0, cy + 4.0, 0),
        "R35": (cx - 2.0, cy + 2.0, 0),
        "U4": (cx - 5.0, cy + 8.0, 0),
        "R32": (cx - 10.0, cy + 6.0, 0),
        "R33": (cx - 10.0, cy + 8.0, 0),
        "R34": (cx - 10.0, cy + 10.0, 0),
        "C53": (cx - 2.0, cy + 6.0, 0),
        "C54": (cx - 2.0, cy + 10.0, 0),
        "C55": (cx + 1.0, cy + 6.0, 0),
        "C56": (cx + 1.0, cy + 8.0, 0),
        "C57": (cx + 1.0, cy + 10.0, 0),
        "R36": (cx + 4.0, cy + 8.0, 0),
        "U5": (cx + 10.0, cy + 4.0, 0),
        "C35": (cx + 14.0, cy + 1.0, 0),
        "C36": (cx + 14.0, cy + 7.0, 0),
        "L14": (cx + 6.0, cy + 0.5, 0),
    }
)

cx, cy = CANS["SH3"]
PLACES.update(
    {
        "U1": (cx - 6.0, cy - 2.0, 0),
        "C1": (cx - 10.0, cy - 2.0, 0),
        "C2": (cx - 6.0, cy - 6.0, 0),
        "C3": (cx - 10.0, cy + 1.5, 0),
        "C4": (cx - 3.0, cy - 6.0, 0),
        "L1": (cx - 12.0, cy - 5.0, 0),
        "L2": (cx - 12.0, cy + 2.0, 90),
        "L3": (cx - 2.0, cy - 6.5, 0),
        "C5": (cx + 2.0, cy - 6.5, 0),
        "C6": (cx - 2.0, cy + 2.0, 0),
        "C7": (cx + 1.0, cy + 2.0, 0),
        "L4": (cx + 4.0, cy + 0.0, 90),
        "C10": (cx + 7.0, cy + 0.0, 0),
        "C12": (cx + 10.0, cy + 0.0, 0),
        "C13": (cx + 7.0, cy + 3.5, 0),
        "C14": (cx + 10.0, cy + 3.5, 0),
        "C8": (cx - 6.0, cy + 6.0, 0),
        "C9": (cx - 3.0, cy + 6.0, 0),
        "C11": (cx + 0.0, cy + 6.0, 0),
        "R1": (cx - 14.0, cy + 6.0, 0),
        "R2": (cx - 14.0, cy + 8.5, 0),
        "R3": (cx - 11.0, cy + 6.0, 0),
        "R4": (cx - 11.0, cy + 8.5, 0),
        "R5": (cx - 8.0, cy + 8.5, 0),
        "Q1": (cx - 14.0, cy - 8.0, 0),
        "Q2": (cx - 11.0, cy - 8.0, 0),
        "Q3": (cx - 8.0, cy - 8.0, 0),
    }
)

cx, cy = CANS["SH4"]
PLACES.update(
    {
        "U2": (cx - 6.0, cy - 2.0, 0),
        "C15": (cx - 10.0, cy - 2.0, 0),
        "C16": (cx - 6.0, cy - 6.0, 0),
        "C17": (cx - 10.0, cy + 1.5, 0),
        "C18": (cx - 3.0, cy - 6.0, 0),
        "L5": (cx - 12.0, cy - 5.0, 0),
        "L8": (cx - 12.0, cy + 2.0, 90),
        "L6": (cx - 2.0, cy - 7.0, 0),
        "L7": (cx + 4.0, cy - 7.0, 90),
        "C19": (cx - 2.0, cy - 3.5, 0),
        "C20": (cx + 1.5, cy + 1.0, 0),
        "C21": (cx + 4.5, cy + 1.0, 0),
        "L9": (cx + 8.0, cy + 1.0, 0),
        "L10": (cx + 11.5, cy + 1.0, 90),
        "C26": (cx + 8.0, cy + 4.5, 0),
        "C27": (cx + 11.5, cy + 4.5, 0),
        "C22": (cx - 6.0, cy + 6.0, 0),
        "C23": (cx - 3.0, cy + 6.0, 0),
        "C24": (cx + 0.0, cy + 6.0, 0),
        "C25": (cx + 3.0, cy + 6.0, 0),
        "R6": (cx - 14.0, cy + 6.0, 0),
        "R7": (cx - 14.0, cy + 8.5, 0),
        "R8": (cx - 11.0, cy + 6.0, 0),
        "R9": (cx - 11.0, cy + 8.5, 0),
        "R10": (cx - 8.0, cy + 8.5, 0),
        "Q4": (cx - 14.0, cy - 8.0, 0),
        "Q5": (cx - 11.0, cy - 8.0, 0),
        "Q6": (cx - 8.0, cy - 8.0, 0),
    }
)

cx, cy = CANS["SH1"]
PLACES.update(
    {
        "U8": (cx - 14.0, cy + 2.0, 0),
        "U6": (cx - 7.0, cy + 2.0, 0),
        "U7": (cx + 0.0, cy + 2.0, 0),
        "FL1": (cx + 8.0, cy - 6.0, 0),
        "L11": (cx + 4.0, cy + 8.0, 0),
        "L12": (cx + 8.0, cy + 8.0, 90),
        "L13": (cx + 12.0, cy + 8.0, 0),
        "C28": (cx + 4.0, cy + 5.0, 0),
        "C29": (cx + 6.5, cy + 5.0, 0),
        "C30": (cx + 9.0, cy + 5.0, 0),
        "C31": (cx + 4.0, cy + 11.0, 0),
        "C32": (cx + 7.0, cy + 11.0, 0),
        "C33": (cx + 10.0, cy + 11.0, 0),
        "C34": (cx + 13.0, cy + 11.0, 0),
        "U3": (cx + 12.0, cy - 1.0, 0),
        "C37": (cx + 12.0, cy - 8.0, 0),
        "C38": (cx + 9.0, cy - 8.0, 0),
        "C39": (cx + 6.0, cy - 8.0, 0),
        "R11": (cx - 14.0, cy - 8.0, 0),
        "R12": (cx - 11.0, cy - 8.0, 0),
        "R13": (cx - 8.0, cy - 8.0, 0),
        "R14": (cx - 5.0, cy - 8.0, 0),
        "R15": (cx - 14.0, cy - 5.5, 0),
        "R16": (cx - 11.0, cy - 5.5, 0),
        "R17": (cx - 8.0, cy - 5.5, 0),
        "D1": (cx + 6.0, cy - 4.0, 0),
        "D2": (cx + 6.0, cy + 0.5, 0),
        "FB1": (cx + 3.0, cy - 4.0, 0),
        "FB2": (cx + 3.0, cy + 0.5, 0),
        "C40": (cx + 0.0, cy - 6.5, 0),
        "C41": (cx + 0.0, cy - 4.0, 0),
        "C42": (cx + 0.0, cy - 1.5, 0),
        "C43": (cx - 3.0, cy - 4.0, 0),
        "C44": (cx - 3.0, cy - 1.5, 0),
        "R18": (cx - 6.0, cy - 6.5, 0),
        "R19": (cx - 6.0, cy - 4.0, 0),
        "R20": (cx - 6.0, cy - 1.5, 0),
        "R21": (cx - 9.0, cy - 6.5, 0),
        "R22": (cx - 9.0, cy - 4.0, 0),
        "R23": (cx - 9.0, cy - 1.5, 0),
        "U9": (cx - 14.0, cy - 2.0, 0),
    }
)

PLACES.update(
    {
        "FB4": (35.0, 70.0, 0),
        "FB5": (35.0, 73.0, 0),
        "FB6": (35.0, 76.0, 0),
        "FB7": (35.0, 79.0, 0),
        "FB8": (40.0, 118.0, 0),
        "FB9": (40.0, 115.0, 0),
        "U13": (45.0, 95.0, 0),
        "C47": (45.0, 88.0, 0),
        "C48": (48.0, 88.0, 0),
        "C49": (51.0, 88.0, 0),
        "C50": (45.0, 91.0, 0),
        "C51": (48.0, 91.0, 0),
        "C52": (51.0, 91.0, 0),
        "JP1": (55.0, 100.0, 0),
    }
)


def footprint_spans(text: str) -> list[tuple[int, int]]:
    """Return [start,end) of each top-level footprint s-expr."""
    spans = []
    for m in re.finditer(r"\n\t\(footprint ", text):
        start = m.start() + 1  # at '('
        i = start
        depth = 0
        while i < len(text):
            c = text[i]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    spans.append((start, i + 1))
                    break
            i += 1
    return spans


def set_at(chunk: str, x: float, y: float, rot: float) -> str:
    if abs(rot % 360) < 1e-9:
        repl = f"(at {x:.4f} {y:.4f})"
    else:
        repl = f"(at {x:.4f} {y:.4f} {rot:.1f})"
    new, n = re.subn(r"\(at [-\d.]+ [-\d.]+(?: [-\d.]+)?\)", repl, chunk, count=1)
    if n != 1:
        raise RuntimeError("at rewrite failed")
    return new


def unlock(chunk: str) -> str:
    return re.sub(
        r"(\(footprint \"[^\"]+\"\n)\t\t\(locked yes\)\n",
        r"\1",
        chunk,
        count=1,
    )


def ensure_locked(chunk: str) -> str:
    if re.match(r"\(footprint \"[^\"]+\"\n\t\t\(locked yes\)", chunk):
        return chunk
    return re.sub(
        r"(\(footprint \"[^\"]+\"\n)",
        r"\1\t\t(locked yes)\n",
        chunk,
        count=1,
    )


def main() -> None:
    text = PCB.read_text()
    backup = PCB.with_suffix(".kicad_pcb.pre-place-v1")
    if not backup.exists():
        shutil.copy2(PCB, backup)

    spans = footprint_spans(text)
    pieces: list[str] = []
    cursor = 0
    moved: list[str] = []
    skipped: list[tuple[str, str]] = []

    for start, end in spans:
        pieces.append(text[cursor:start])
        chunk = text[start:end]
        rm = re.search(r'\(property "Reference" "([^"]+)"', chunk)
        if not rm:
            pieces.append(chunk)
            cursor = end
            continue
        ref = rm.group(1)
        if ref in LOCKED_REFS:
            pieces.append(ensure_locked(chunk))
            skipped.append((ref, "hard-locked"))
        elif ref in PLACES:
            x, y, rot = PLACES[ref]
            chunk = unlock(chunk)
            chunk = set_at(chunk, x, y, rot)
            pieces.append(chunk)
            moved.append(ref)
        else:
            pieces.append(unlock(chunk))
            skipped.append((ref, "no-target"))
        cursor = end
    pieces.append(text[cursor:])
    new_text = "".join(pieces)

    if "filled/capped vias under PA" not in new_text:
        note = (
            '\n\t(gr_text "FAB: ENIG finish; filled/capped vias under PA EPs; '
            'controlled impedance 50 Ohm +/-10% on RF (see docs/layout-notes.md)"\n'
            '\t\t(at 100 125 0)\n'
            '\t\t(layer "Cmts.User")\n'
            '\t\t(uuid "a1111111-1111-4111-a111-111111111101")\n'
            "\t\t(effects\n"
            "\t\t\t(font\n"
            "\t\t\t\t(size 1.2 1.2)\n"
            "\t\t\t\t(thickness 0.18)\n"
            "\t\t\t)\n"
            "\t\t\t(justify left bottom)\n"
            "\t\t)\n"
            "\t)"
        )
        new_text = new_text.rstrip()
        if new_text.endswith(")"):
            new_text = new_text[:-1] + note + "\n)\n"

    for name in ("U1", "U2"):
        tag = f"PA_HEATSINK_MASK_{name}"
        if tag in new_text:
            continue
        x, y, _ = PLACES[name]
        uid_n = name[1]
        rect = (
            f"\n\t(gr_rect\n"
            f"\t\t(start {x-2.5:.3f} {y-2.5:.3f})\n"
            f"\t\t(end {x+2.5:.3f} {y+2.5:.3f})\n"
            f'\t\t(layer "B.Mask")\n'
            f'\t\t(uuid "b{uid_n}111111-1111-4111-b111-11111111110{uid_n}")\n'
            f"\t\t(stroke\n"
            f"\t\t\t(width 0.05)\n"
            f"\t\t\t(type solid)\n"
            f"\t\t)\n"
            f"\t\t(fill yes)\n"
            f"\t)\n"
            f'\n\t(gr_text "{tag}: B.Cu heatsink contact (ENIG)"\n'
            f"\t\t(at {x:.3f} {y+3.2:.3f} 0)\n"
            f'\t\t(layer "B.Fab")\n'
            f'\t\t(uuid "c{uid_n}111111-1111-4111-c111-11111111110{uid_n}")\n'
            f"\t\t(effects\n"
            f"\t\t\t(font\n"
            f"\t\t\t\t(size 0.8 0.8)\n"
            f"\t\t\t\t(thickness 0.12)\n"
            f"\t\t\t)\n"
            f"\t\t\t(justify left)\n"
            f"\t\t)\n"
            f"\t)"
        )
        new_text = new_text.rstrip()
        if new_text.endswith(")"):
            new_text = new_text[:-1] + rect + "\n)\n"

    PCB.write_text(new_text)
    print(f"backup: {backup}")
    print(f"moved {len(moved)}")
    print(f"skipped {len(skipped)}")
    missing = sorted(set(PLACES) - set(moved))
    print(f"targets not on board / not moved: {missing}")


if __name__ == "__main__":
    main()
