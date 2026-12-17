#!/usr/bin/env python3
"""Retune U1/U2 RFIN stabilizer+match and RFOUT match networks (layout-v1)."""
from __future__ import annotations

import re
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UHF = ROOT / "RF-power.kicad_sch"
VHF = ROOT / "RF-power-vhf.kicad_sch"


def new_uuid() -> str:
    return str(uuid.uuid4())


def set_props(text: str, ref: str, props: dict[str, str]) -> str:
    """Update Value/Footprint/MPN/etc for a symbol instance by Reference."""
    pat = re.compile(
        rf'(\(symbol\n\t\t\(lib_id "[^"]+"\)\n\t\t\(at [^\n]+\)\n(?:.*?\n)*?\t\t\(property "Reference" "{re.escape(ref)}"(?:\n.*?)?\n\t\t\)(?:\n.*?)?)(\n\t\t\(instances|\n\t\))',
        re.DOTALL,
    )

    def repl_block(m: re.Match) -> str:
        block = m.group(0)
        # narrower: find symbol that contains Reference ref as instance
        return m.group(0)

    # Walk symbol instances after lib_symbols
    ls = text.find("(lib_symbols")
    depth = 0
    j = ls
    while j < len(text):
        if text[j] == "(":
            depth += 1
        elif text[j] == ")":
            depth -= 1
            if depth == 0:
                j += 1
                break
        j += 1
    head, body = text[:j], text[j:]

    out = []
    i = 0
    while True:
        k = body.find("(symbol\n", i)
        if k < 0:
            out.append(body[i:])
            break
        out.append(body[i:k])
        depth = 0
        p = k
        while p < len(body):
            if body[p] == "(":
                depth += 1
            elif body[p] == ")":
                depth -= 1
                if depth == 0:
                    p += 1
                    break
            p += 1
        block = body[k:p]
        if re.search(rf'\(property "Reference" "{re.escape(ref)}"', block):
            for key, val in props.items():
                # property may or may not exist
                prop_re = re.compile(
                    rf'(\(property "{re.escape(key)}" ")([^"]*)(")',
                )
                if prop_re.search(block):
                    block = prop_re.sub(rf"\g<1>{val}\g<3>", block, count=1)
                else:
                    # insert before first (pin
                    pin_at = block.find('\n\t\t(pin "')
                    if pin_at < 0:
                        pin_at = block.find("\n\t\t(instances")
                    insert = (
                        f'\n\t\t(property "{key}" "{val}"\n'
                        f"\t\t\t(at 0 0 0)\n"
                        f"\t\t\t(hide yes)\n"
                        f"\t\t\t(show_name no)\n"
                        f"\t\t\t(do_not_autoplace no)\n"
                        f"\t\t\t(effects\n"
                        f"\t\t\t\t(font\n"
                        f"\t\t\t\t\t(size 1.27 1.27)\n"
                        f"\t\t\t\t)\n"
                        f"\t\t\t)\n"
                        f"\t\t)"
                    )
                    block = block[:pin_at] + insert + block[pin_at:]
            # Description if provided via props
        out.append(block)
        i = p
    return head + "".join(out)


def set_dnp(text: str, ref: str, dnp: bool = True) -> str:
    ls = text.find("(lib_symbols")
    depth = 0
    j = ls
    while j < len(text):
        if text[j] == "(":
            depth += 1
        elif text[j] == ")":
            depth -= 1
            if depth == 0:
                j += 1
                break
        j += 1
    head, body = text[:j], text[j:]
    out = []
    i = 0
    while True:
        k = body.find("(symbol\n", i)
        if k < 0:
            out.append(body[i:])
            break
        out.append(body[i:k])
        depth = 0
        p = k
        while p < len(body):
            if body[p] == "(":
                depth += 1
            elif body[p] == ")":
                depth -= 1
                if depth == 0:
                    p += 1
                    break
            p += 1
        block = body[k:p]
        if re.search(rf'\(property "Reference" "{re.escape(ref)}"', block):
            block = re.sub(
                r"\(dnp (yes|no)\)",
                f"(dnp {'yes' if dnp else 'no'})",
                block,
                count=1,
            )
        out.append(block)
        i = p
    return head + "".join(out)


def make_cap(ref: str, value: str, x: float, y: float, rot: float, mpn: str, desc: str, path: str, voltage: str = "50V") -> str:
    uid = new_uuid()
    return f'''
	(symbol
		(lib_id "Device:C")
		(at {x} {y} {rot})
		(unit 1)
		(body_style 1)
		(exclude_from_sim no)
		(in_bom yes)
		(on_board yes)
		(in_pos_files yes)
		(dnp no)
		(uuid "{uid}")
		(property "Reference" "{ref}"
			(at {x + 2.54} {y - 2.54} {0 if rot in (0, 180) else 90})
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
				(justify left)
			)
		)
		(property "Value" "{value}"
			(at {x + 2.54} {y} {0 if rot in (0, 180) else 90})
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
				(justify left)
			)
		)
		(property "Footprint" "Capacitor_SMD:C_0402_1005Metric"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Datasheet" ""
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Description" "{desc}"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "MPN" "{mpn}"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Manufacturer" "Murata"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Voltage" "{voltage}"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(pin "1"
			(uuid "{new_uuid()}")
		)
		(pin "2"
			(uuid "{new_uuid()}")
		)
		(instances
			(project "sdr-repeater"
				(path "{path}"
					(reference "{ref}")
					(unit 1)
				)
			)
		)
	)
'''


def make_ind(ref: str, value: str, x: float, y: float, rot: float, mpn: str, fp: str, desc: str, path: str, mfr: str = "Coilcraft") -> str:
    uid = new_uuid()
    return f'''
	(symbol
		(lib_id "Device:L")
		(at {x} {y} {rot})
		(unit 1)
		(body_style 1)
		(exclude_from_sim no)
		(in_bom yes)
		(on_board yes)
		(in_pos_files yes)
		(dnp no)
		(uuid "{uid}")
		(property "Reference" "{ref}"
			(at {x + 2.54} {y - 1.27} 0)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
				(justify left)
			)
		)
		(property "Value" "{value}"
			(at {x + 2.54} {y + 1.27} 0)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
				(justify left)
			)
		)
		(property "Footprint" "{fp}"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Datasheet" ""
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Description" "{desc}"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "MPN" "{mpn}"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Manufacturer" "{mfr}"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(pin "1"
			(uuid "{new_uuid()}")
		)
		(pin "2"
			(uuid "{new_uuid()}")
		)
		(instances
			(project "sdr-repeater"
				(path "{path}"
					(reference "{ref}")
					(unit 1)
				)
			)
		)
	)
'''


def make_res(ref: str, value: str, x: float, y: float, rot: float, mpn: str, desc: str, path: str, mfr: str = "Susumu") -> str:
    uid = new_uuid()
    return f'''
	(symbol
		(lib_id "Device:R")
		(at {x} {y} {rot})
		(unit 1)
		(body_style 1)
		(exclude_from_sim no)
		(in_bom yes)
		(on_board yes)
		(in_pos_files yes)
		(dnp no)
		(uuid "{uid}")
		(property "Reference" "{ref}"
			(at {x + 2.54} {y - 1.27} 0)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
				(justify left)
			)
		)
		(property "Value" "{value}"
			(at {x + 2.54} {y + 1.27} 0)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
				(justify left)
			)
		)
		(property "Footprint" "Resistor_SMD:R_0402_1005Metric"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Datasheet" ""
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Description" "{desc}"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "MPN" "{mpn}"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Manufacturer" "{mfr}"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(pin "1"
			(uuid "{new_uuid()}")
		)
		(pin "2"
			(uuid "{new_uuid()}")
		)
		(instances
			(project "sdr-repeater"
				(path "{path}"
					(reference "{ref}")
					(unit 1)
				)
			)
		)
	)
'''


def make_wire(x1: float, y1: float, x2: float, y2: float) -> str:
    return f'''
	(wire
		(pts
			(xy {x1} {y1}) (xy {x2} {y2})
		)
		(stroke
			(width 0)
			(type default)
		)
		(uuid "{new_uuid()}")
	)
'''


def make_junction(x: float, y: float) -> str:
    return f'''
	(junction
		(at {x} {y})
		(diameter 0)
		(color 0 0 0 0)
		(uuid "{new_uuid()}")
	)
'''


def make_pwr(ref: str, value: str, x: float, y: float, path: str) -> str:
    """GND power symbol."""
    lib = "power:GND" if value == "GND" else f"power:{value}"
    return f'''
	(symbol
		(lib_id "{lib}")
		(at {x} {y} 0)
		(unit 1)
		(body_style 1)
		(exclude_from_sim no)
		(in_bom yes)
		(on_board yes)
		(in_pos_files yes)
		(dnp no)
		(uuid "{new_uuid()}")
		(property "Reference" "{ref}"
			(at {x} {y - 2.54} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Value" "{value}"
			(at {x} {y + 2.54} 0)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Footprint" ""
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Datasheet" ""
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Description" ""
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(pin "1"
			(uuid "{new_uuid()}")
		)
		(instances
			(project "sdr-repeater"
				(path "{path}"
					(reference "{ref}")
					(unit 1)
				)
			)
		)
	)
'''


def sheet_path(text: str) -> str:
    m = re.search(r'\(path "([^"]+)"\s*\n\t\t\t\t\t\(reference "', text)
    # get from an existing instances path
    m = re.search(r'\(instances\s*\n\t\t\t\(project "sdr-repeater"\s*\n\t\t\t\t\(path "([^"]+)"', text)
    if not m:
        raise RuntimeError("sheet path not found")
    return m.group(1)


def append_before_sheet_instances(text: str, chunk: str) -> str:
    marker = "\n\t(sheet_instances"
    if marker not in text:
        marker = "\n(sheet_instances"
    idx = text.rfind(marker)
    if idx < 0:
        # append before final )
        idx = text.rfind("\n)")
    return text[:idx] + chunk + text[idx:]


def update_uhf(text: str) -> str:
    path = sheet_path(text)
    # Input match C1/L1/C3
    text = set_props(
        text,
        "C1",
        {
            "Value": "22p",
            "MPN": "GJM1555C1H220FB01D",
            "MP": "GJM1555C1H220FB01D",
            "PN": "490-17796-1-ND",
            "Description": "UHF RFIN series C 22pF C0G 50V 0402",
            "Voltage": "50V",
        },
    )
    text = set_props(
        text,
        "L1",
        {
            "Value": "12nH",
            "MPN": "0402HP-12NXGRW",
            "PN": "994-0402HP-12NXGRW",
            "Footprint": "Inductor_SMD:L_0402_1005Metric",
            "Description": "UHF RFIN shunt L 12nH Coilcraft 0402HP",
            "Manufacturer": "Coilcraft",
        },
    )
    text = set_props(
        text,
        "C3",
        {
            "Value": "33p",
            "MPN": "GJM1555C1H330FB01D",
            "Description": "UHF RFIN series C 33pF C0G 50V 0402",
            "Voltage": "50V",
        },
    )
    # Output match
    text = set_props(
        text,
        "L3",
        {
            "Value": "56nH",
            "MPN": "744912156",
            "MP": "744912156",
            "PN": "732-5641-1-ND",
            "Footprint": "SDR-lib:L_Wurth_WE-CAIR-4248",
            "Datasheet": "https://www.we-online.com/components/products/datasheet/744912156.pdf",
            "Description": "UHF Lfeed 56nH WE-CAIR 4248",
            "Manufacturer": "Wurth Elektronik",
        },
    )
    text = set_props(
        text,
        "C6",
        {
            "Value": "47p",
            "MPN": "100A470JW150XT1K",
            "MP": "100A470JW150XT1K",
            "PN": "478-100A470JW150XT1KCT-ND",
            "Footprint": "SDR-lib:C_0505_1414Metric",
            "Description": "UHF output C1 shunt 47pF ATC 100A 150V porcelain 0505",
            "Voltage": "150V",
            "Manufacturer": "KYOCERA AVX",
        },
    )
    text = set_props(
        text,
        "L4",
        {
            "Value": "10nH",
            "MPN": "0807SQ-10NGLC",
            "MP": "0807SQ-10NGLC",
            "PN": "0807SQ-10NGLC",
            "Footprint": "SDR-lib:L_Coilcraft_0807SQ",
            "Datasheet": "https://www.coilcraft.com/getmedia/b4a6ff85-4c1f-448e-aea7-541369538706/sq_spring.pdf",
            "Description": "UHF output L1 series 10.2nH Coilcraft 0807SQ",
            "Manufacturer": "Coilcraft",
        },
    )
    text = set_props(
        text,
        "C10",
        {
            "Value": "22p",
            "MPN": "GRM1555C2A220GA01D",
            "MP": "GRM1555C2A220GA01D",
            "PN": "490-GRM1555C2A220GA01DCT-ND",
            "Description": "UHF output C2 shunt 22pF C0G 100V 0402",
            "Voltage": "100V",
            "Manufacturer": "Murata",
        },
    )
    text = set_props(
        text,
        "C13",
        {
            "Value": "39p",
            "MPN": "GRM1555C2A390GA01D",
            "MP": "GRM1555C2A390GA01D",
            "PN": "490-GRM1555C2A390GA01DCT-ND",
            "Description": "UHF output Cblk series 39pF C0G 100V 0402",
            "Voltage": "100V",
            "Manufacturer": "Murata",
        },
    )

    # RFIN node ~130.81 on spine after C3 (121.92-124.46) before U1
    # Place series stabilizer 82||12nH on spine, then shunt damper below RFIN
    # Break spine: currently 121.92-124.46 then gap to U1. Insert at 130.81.
    # Add wire from 124.46 to 128.27 into parallel network, out 133.35 to 140-ish U1.

    fp0402 = "Inductor_SMD:L_0402_1005Metric"
    chunk = ""
    # Series stabilizer: R50 || L23 between x=128.27 and x=133.35 at y=113.03
    # R horizontal rot=90 (KiCad R rot 0 is vertical); Device:R at rot=90 is series on H wire
    chunk += make_res(
        "R50",
        "82",
        130.81,
        110.49,
        0,
        "RG1005P-820-B-T5",
        "UHF RFIN series stabilizer 82 ohm thin-film (parallel with L23)",
        path,
        "Susumu",
    )
    chunk += make_ind(
        "L23",
        "12nH",
        130.81,
        115.57,
        0,
        "0402HP-12NXGRW",
        fp0402,
        "UHF RFIN series stabilizer 12nH (parallel with R50)",
        path,
    )
    # Connect parallel: left node 128.27,113.03 and right 133.35,113.03
    chunk += make_wire(124.46, 113.03, 128.27, 113.03)
    chunk += make_junction(128.27, 113.03)
    chunk += make_wire(128.27, 113.03, 128.27, 110.49)
    chunk += make_wire(128.27, 113.03, 128.27, 115.57)
    chunk += make_wire(128.27, 110.49, 133.35, 110.49)  # through R50 pins approx
    chunk += make_wire(128.27, 115.57, 133.35, 115.57)  # through L23
    chunk += make_wire(133.35, 110.49, 133.35, 113.03)
    chunk += make_wire(133.35, 115.57, 133.35, 113.03)
    chunk += make_junction(133.35, 113.03)
    chunk += make_wire(133.35, 113.03, 140.97, 113.03)

    # Shunt LF damper at RFIN node 133.35: R51 series then L24+L25 to GND
    # Device:R rot=0 vertical: pin at center and below
    chunk += make_res(
        "R51",
        "22",
        133.35,
        118.11,
        0,
        "RC0402FR-0722RL",
        "UHF RFIN LF damper series 22 ohm",
        path,
        "Yageo",
    )
    chunk += make_ind(
        "L24",
        "47nH",
        133.35,
        123.19,
        0,
        "0402HP-47NXGRW",
        fp0402,
        "UHF RFIN LF damper 47nH (1 of 2 series)",
        path,
    )
    chunk += make_ind(
        "L25",
        "47nH",
        133.35,
        128.27,
        0,
        "0402HP-47NXGRW",
        fp0402,
        "UHF RFIN LF damper 47nH (2 of 2 series)",
        path,
    )
    chunk += make_wire(133.35, 113.03, 133.35, 116.84)
    chunk += make_junction(133.35, 113.03)
    chunk += make_pwr("#PWR50", "GND", 133.35, 133.35, path)

    return append_before_sheet_instances(text, chunk)


def update_vhf(text: str) -> str:
    path = sheet_path(text)
    # --- VHF RFIN 5-element ladder: shunt33p - series47n - shunt47p - series68n - shunt15p
    # Repurpose C15 (was series) -> shunt 33p at first node
    # L5 (was shunt) -> series 47nH
    # C17 (was series) -> shunt 47p
    # Add L29 series 68nH, C78 shunt 15p

    # Current geometry: C15 series @107.95, L5 shunt @113.03, C17 series @118.11
    # Convert to ladder by rotating orientations via position updates is hard;
    # instead update values/MPNs and add L29/C78, plus rewire comments in Description.
    # Practical approach matching "repurpose C15/L5/C17":
    # Keep geometric T for C15/L5/C17 but user asked for shunt-series-shunt-series-shunt.
    # Re-place: move C15 to shunt (rot 0 below), L5 to series (rot 90 on spine), C17 shunt,
    # add L29 series, C78 shunt.

    text = set_props(
        text,
        "C15",
        {
            "Value": "33p",
            "MPN": "GJM1555C1H330FB01D",
            "MP": "GJM1555C1H330FB01D",
            "PN": "490-16377-1-ND",
            "Description": "VHF RFIN ladder shunt C 33pF C0G 50V",
            "Voltage": "50V",
        },
    )
    text = set_props(
        text,
        "L5",
        {
            "Value": "47nH",
            "MPN": "0402HP-47NXGRW",
            "PN": "994-0402HP-47NXGRW",
            "Footprint": "Inductor_SMD:L_0402_1005Metric",
            "Description": "VHF RFIN ladder series L 47nH Coilcraft 0402HP",
            "Manufacturer": "Coilcraft",
        },
    )
    text = set_props(
        text,
        "C17",
        {
            "Value": "47p",
            "MPN": "GJM1555C1H470FB01D",
            "MP": "GJM1555C1H470FB01D",
            "PN": "490-16376-1-ND",
            "Description": "VHF RFIN ladder shunt C 47pF C0G 50V",
            "Voltage": "50V",
        },
    )

    # Rotate C15/C17 from series (90) to shunt (0) and L5 from shunt (0) to series (90)
    # by rewriting (at ...) on those symbols
    def re_at(text: str, ref: str, x: float, y: float, rot: float) -> str:
        ls = text.find("(lib_symbols")
        depth = 0
        j = ls
        while j < len(text):
            if text[j] == "(":
                depth += 1
            elif text[j] == ")":
                depth -= 1
                if depth == 0:
                    j += 1
                    break
            j += 1
        head, body = text[:j], text[j:]
        out = []
        i = 0
        while True:
            k = body.find("(symbol\n", i)
            if k < 0:
                out.append(body[i:])
                break
            out.append(body[i:k])
            depth = 0
            p = k
            while p < len(body):
                if body[p] == "(":
                    depth += 1
                elif body[p] == ")":
                    depth -= 1
                    if depth == 0:
                        p += 1
                        break
                p += 1
            block = body[k:p]
            if re.search(rf'\(property "Reference" "{re.escape(ref)}"', block):
                block = re.sub(
                    r"\(at [\d.\-]+ [\d.\-]+ [\d.\-]+\)",
                    f"(at {x} {y} {rot})",
                    block,
                    count=1,
                )
            out.append(block)
            i = p
        return head + "".join(out)

    # Ladder placement on spine:
    # nodeA 104.14: C15 shunt down
    # series L5 between 106.68 and 111.76
    # nodeB 113.03: C17 shunt (reuse junction)
    # series L29 between 114.3 and 119.38
    # nodeC 121.92: C78 shunt
    text = re_at(text, "C15", 104.14, 118.11, 0)
    text = re_at(text, "L5", 109.22, 113.03, 90)
    text = re_at(text, "C17", 113.03, 118.11, 0)

    # Output match
    text = set_props(
        text,
        "L6",
        {
            "Value": "82nH",
            "MPN": "744912182",
            "MP": "744912182",
            "PN": "732-5643-1-ND",
            "Footprint": "SDR-lib:L_Wurth_WE-CAIR-4248",
            "Datasheet": "https://www.we-online.com/components/products/datasheet/744912182.pdf",
            "Description": "VHF Lfeed 82nH WE-CAIR (single equiv of ~80nH)",
            "Manufacturer": "Wurth Elektronik",
        },
    )
    text = set_dnp(text, "L7", True)
    text = set_props(
        text,
        "L7",
        {
            "Description": "DNP: former parallel Lfeed; replaced by single L6 82nH",
        },
    )
    text = set_props(
        text,
        "C20",
        {
            "Value": "100p",
            "MPN": "GRM1555C2A101GA01D",
            "MP": "GRM1555C2A101GA01D",
            "Footprint": "Capacitor_SMD:C_0402_1005Metric",
            "Description": "VHF output C1 shunt 100pF C0G 100V 0402",
            "Voltage": "100V",
            "Manufacturer": "Murata",
        },
    )
    text = set_props(
        text,
        "L8",
        {
            "Value": "8.2nH",
            "MPN": "0603DC-8N2XGRW",
            "PN": "4652-0603DC-8N2XGRW-ND",
            "Footprint": "SDR-lib:L_Coilcraft_0603DC",
            "Description": "VHF output L1 series 8.2nH Coilcraft 0603DC",
            "Manufacturer": "Coilcraft",
        },
    )
    text = set_dnp(text, "L21", True)
    text = set_props(
        text,
        "C21",
        {
            "Value": "100p",
            "MPN": "GRM1555C2A101GA01D",
            "Footprint": "Capacitor_SMD:C_0402_1005Metric",
            "Description": "VHF output C2 shunt 100pF C0G 100V 0402",
            "Voltage": "100V",
            "Manufacturer": "Murata",
        },
    )
    text = set_dnp(text, "L9", True)
    text = set_props(
        text,
        "L10",
        {
            "Value": "33nH",
            "MPN": "744912133",
            "MP": "744912133",
            "PN": "732-5640-1-ND",
            "Footprint": "SDR-lib:L_Wurth_WE-CAIR-4248",
            "Datasheet": "https://www.we-online.com/components/products/datasheet/744912133.pdf",
            "Description": "VHF output L2 series 33nH WE-CAIR",
            "Manufacturer": "Wurth Elektronik",
        },
    )
    text = set_props(
        text,
        "C24",
        {
            "Value": "27p",
            "MPN": "GRM1555C2A270GA01D",
            "Footprint": "Capacitor_SMD:C_0402_1005Metric",
            "Description": "VHF output C3 shunt 27pF C0G 100V 0402",
            "Voltage": "100V",
            "Manufacturer": "Murata",
        },
    )
    text = set_props(
        text,
        "C27",
        {
            "Value": "39p",
            "MPN": "GRM1555C2A390GA01D",
            "Footprint": "Capacitor_SMD:C_0402_1005Metric",
            "Description": "VHF output Cblk series 39pF C0G 100V 0402",
            "Voltage": "100V",
            "Manufacturer": "Murata",
        },
    )
    text = set_dnp(text, "C26", True)

    fp0402 = "Inductor_SMD:L_0402_1005Metric"
    chunk = ""
    # Extra ladder elements L29 (68nH series) and C78 (15p shunt)
    chunk += make_ind(
        "L29",
        "68nH",
        118.11,
        113.03,
        90,
        "0402HPH-68NXGRW",
        fp0402,
        "VHF RFIN ladder series L 68nH Coilcraft 0402HPH",
        path,
    )
    chunk += make_cap(
        "C78",
        "15p",
        121.92,
        118.11,
        0,
        "GJM1555C1H150FB01D",
        "VHF RFIN ladder shunt C 15pF C0G 50V",
        path,
        "50V",
    )
    # Wires for ladder continuity (spine gaps)
    chunk += make_wire(100.33, 113.03, 104.14, 113.03)
    chunk += make_junction(104.14, 113.03)
    chunk += make_wire(104.14, 113.03, 104.14, 115.57)  # to C15
    chunk += make_wire(111.76, 113.03, 113.03, 113.03)
    chunk += make_junction(113.03, 113.03)
    chunk += make_wire(113.03, 113.03, 113.03, 115.57)  # to C17
    chunk += make_wire(114.3, 113.03, 116.84, 113.03)  # into L29
    chunk += make_wire(119.38, 113.03, 121.92, 113.03)
    chunk += make_junction(121.92, 113.03)
    chunk += make_wire(121.92, 113.03, 121.92, 115.57)  # to C78
    chunk += make_wire(121.92, 113.03, 124.46, 113.03)

    # Stabilizer + damper (same as UHF) after ladder into U2 RFIN
    chunk += make_res(
        "R52",
        "82",
        130.81,
        110.49,
        0,
        "RG1005P-820-B-T5",
        "VHF RFIN series stabilizer 82 ohm thin-film (parallel with L26)",
        path,
        "Susumu",
    )
    chunk += make_ind(
        "L26",
        "12nH",
        130.81,
        115.57,
        0,
        "0402HP-12NXGRW",
        fp0402,
        "VHF RFIN series stabilizer 12nH (parallel with R52)",
        path,
    )
    chunk += make_wire(124.46, 113.03, 128.27, 113.03)
    chunk += make_junction(128.27, 113.03)
    chunk += make_wire(128.27, 113.03, 128.27, 110.49)
    chunk += make_wire(128.27, 113.03, 128.27, 115.57)
    chunk += make_wire(128.27, 110.49, 133.35, 110.49)
    chunk += make_wire(128.27, 115.57, 133.35, 115.57)
    chunk += make_wire(133.35, 110.49, 133.35, 113.03)
    chunk += make_wire(133.35, 115.57, 133.35, 113.03)
    chunk += make_junction(133.35, 113.03)
    chunk += make_wire(133.35, 113.03, 140.97, 113.03)

    chunk += make_res(
        "R53",
        "22",
        133.35,
        118.11,
        0,
        "RC0402FR-0722RL",
        "VHF RFIN LF damper series 22 ohm",
        path,
        "Yageo",
    )
    chunk += make_ind(
        "L27",
        "47nH",
        133.35,
        123.19,
        0,
        "0402HP-47NXGRW",
        fp0402,
        "VHF RFIN LF damper 47nH (1 of 2 series)",
        path,
    )
    chunk += make_ind(
        "L28",
        "47nH",
        133.35,
        128.27,
        0,
        "0402HP-47NXGRW",
        fp0402,
        "VHF RFIN LF damper 47nH (2 of 2 series)",
        path,
    )
    chunk += make_wire(133.35, 113.03, 133.35, 116.84)
    chunk += make_pwr("#PWR51", "GND", 133.35, 133.35, path)

    return append_before_sheet_instances(text, chunk)


def main() -> None:
    uhf = UHF.read_text()
    vhf = VHF.read_text()
    UHF.write_text(update_uhf(uhf))
    VHF.write_text(update_vhf(vhf))
    print("Updated", UHF)
    print("Updated", VHF)


if __name__ == "__main__":
    main()
