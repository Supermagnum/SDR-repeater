#!/usr/bin/env python3
"""Place PA temperature-sensing footprints (move/rotate only; keep UUID/path)."""
from __future__ import annotations

import re
from pathlib import Path

PCB = Path(__file__).resolve().parents[1] / "sdr-repeater.kicad_pcb"

LOCKED_REFS = {"SH1", "SH2", "SH3", "SH4", "J1", "J2", "J3", "FB4", "FB5", "FB6", "FB7", "FB8", "FB9"}

# NTC + 10 nF inside PA cans, next to GRF5604 (thermal to GND pour). F.Cu only.
# Pull-up / 1k / 100nF outside PA cans, next to ADS1118 U9.
PLACES: dict[str, tuple[float, float, float]] = {
    # UHF SH3 / U1
    "TH1": (94.50, 100.50, 0.0),
    "C58": (96.50, 100.50, 90.0),
    # VHF SH4 / U2
    "TH2": (134.70, 100.50, 0.0),
    "C60": (136.70, 100.50, 90.0),
    # Near U9, outside SH1 wall / PA cans (left of ADS1118)
    "R37": (112.00, 34.50, 0.0),  # 10k UHF pull-up
    "R38": (112.00, 36.50, 90.0),  # 1k UHF series
    "C59": (114.00, 36.50, 0.0),  # 100n UHF
    "R39": (112.00, 38.50, 0.0),  # 10k VHF pull-up
    "R40": (112.00, 40.50, 90.0),  # 1k VHF series
    "C61": (114.00, 40.50, 0.0),  # 100n VHF
}


def footprint_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    i = 0
    while True:
        start = text.find('(footprint "', i)
        if start < 0:
            break
        depth = 0
        j = start
        while j < len(text):
            c = text[j]
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    spans.append((start, j + 1))
                    break
            j += 1
        i = start + 1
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


def main() -> None:
    text = PCB.read_text()
    spans = footprint_spans(text)
    pieces: list[str] = []
    cursor = 0
    moved: list[str] = []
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
            pieces.append(chunk)
        elif ref in PLACES:
            x, y, rot = PLACES[ref]
            pieces.append(set_at(chunk, x, y, rot))
            moved.append(ref)
        else:
            pieces.append(chunk)
        cursor = end
    pieces.append(text[cursor:])
    PCB.write_text("".join(pieces))
    missing = sorted(set(PLACES) - set(moved))
    print("moved", ",".join(moved))
    if missing:
        raise SystemExit(f"missing refs: {missing}")


if __name__ == "__main__":
    main()
