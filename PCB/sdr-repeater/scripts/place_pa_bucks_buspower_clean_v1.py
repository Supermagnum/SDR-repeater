#!/usr/bin/env python3
"""Replace kludged PA bucks on buspower with a clean, spaced dual-TPS62130 layout.

Restores buspower from the FB-split baseline (no RF-sheet bucks), switches to A3,
and places UHF + VHF converters as two readable application circuits.
"""

from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUS = ROOT / "buspower.kicad_sch"
BASELINE = Path("/tmp/buspower_fb_only.kicad_sch")
BP = ROOT / "backplane-3U" / "fpga-pcie-power.kicad_sch"

# KiCad schematic default grid (50 mil).
GRID = 1.27


def snap(v: float) -> float:
    """Snap to 1.27 mm grid; keep two-decimal KiCad-style values."""
    return round(round(v / GRID) * GRID, 2)


def uid() -> str:
    return str(uuid.uuid4())


def extract_lib_symbol(text: str, name: str) -> str:
    idx = text.find(f'(symbol "{name}"')
    if idx < 0:
        raise RuntimeError(f"missing {name}")
    depth = 0
    for i in range(idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[idx : i + 1]
    raise RuntimeError("unclosed symbol")


def insert_lib(sheet: str, lib_sym: str) -> str:
    # Skip if this exact lib symbol name is already embedded.
    mname = re.search(r'\(symbol "([^"]+)"', lib_sym)
    if mname and f'(symbol "{mname.group(1)}"' in sheet:
        return sheet
    m = re.search(r"\t\(lib_symbols", sheet)
    idx = m.start()
    depth = 0
    for i in range(idx, len(sheet)):
        if sheet[i] == "(":
            depth += 1
        elif sheet[i] == ")":
            depth -= 1
            if depth == 0:
                end = i
                break
    nested = "\n\t\t" + lib_sym.replace("\n", "\n\t")
    return sheet[:end] + nested + "\n\t" + sheet[end:]


def set_paper_a3(sheet: str) -> str:
    return re.sub(r'\(paper "[^"]+"\)', '(paper "A3")', sheet, count=1)


def prop(name: str, value: str, at: str, hide: bool = False, justify: str | None = "right") -> str:
    hide_l = "\n\t\t\t(hide yes)" if hide else ""
    just = f"\n\t\t\t\t(justify {justify})" if justify else ""
    return f"""\t\t(property "{name}" "{value}"
\t\t\t(at {at}){hide_l}
\t\t\t(show_name no)
\t\t\t(do_not_autoplace no)
\t\t\t(effects
\t\t\t\t(font
\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t){just}
\t\t\t)
\t\t)"""


def passive(lib_id: str, ref: str, value: str, x: float, y: float, rot: float, fp: str) -> str:
    return f"""\t(symbol
\t\t(lib_id "{lib_id}")
\t\t(at {x} {y} {rot})
\t\t(unit 1)
\t\t(body_style 1)
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(in_pos_files yes)
\t\t(dnp no)
\t\t(uuid "{uid()}")
{prop("Reference", ref, f"{x + 2.54} {y - 1.27} 0", justify="left")}
{prop("Value", value, f"{x + 2.54} {y + 1.27} 0", justify="left")}
{prop("Footprint", fp, f"{x} {y} 0", hide=True, justify=None)}
{prop("Datasheet", "", f"{x} {y} 0", hide=True, justify=None)}
{prop("Description", "", f"{x} {y} 0", hide=True, justify=None)}
\t\t(pin "1"
\t\t\t(uuid "{uid()}")
\t\t)
\t\t(pin "2"
\t\t\t(uuid "{uid()}")
\t\t)
\t)"""


def tps(ref: str, x: float, y: float) -> str:
    pins = "\n".join(f'\t\t(pin "{n}"\n\t\t\t(uuid "{uid()}")\n\t\t)' for n in range(1, 18))
    return f"""\t(symbol
\t\t(lib_id "Regulator_Switching:TPS62130")
\t\t(at {x} {y} 0)
\t\t(unit 1)
\t\t(body_style 1)
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(in_pos_files yes)
\t\t(dnp no)
\t\t(uuid "{uid()}")
{prop("Reference", ref, f"{x} {y - 16.51} 0", justify="left")}
{prop("Value", "TPS62130", f"{x} {y + 16.51} 0", justify="left")}
{prop("Footprint", "Package_DFN_QFN:VQFN-16-1EP_3x3mm_P0.5mm_EP1.68x1.68mm_ThermalVias", f"{x} {y} 0", hide=True, justify=None)}
{prop("Datasheet", "https://www.ti.com/lit/ds/symlink/tps62130.pdf", f"{x} {y} 0", hide=True, justify=None)}
{prop("Description", "3V-17V 3A buck", f"{x} {y} 0", hide=True, justify=None)}
{prop("MPN", "TPS62130", f"{x} {y} 0", hide=True, justify=None)}
{pins}
\t)"""


def pwr(lib_id: str, ref: str, value: str, x: float, y: float) -> str:
    return f"""\t(symbol
\t\t(lib_id "{lib_id}")
\t\t(at {x} {y} 0)
\t\t(unit 1)
\t\t(body_style 1)
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(in_pos_files yes)
\t\t(dnp no)
\t\t(fields_autoplaced yes)
\t\t(uuid "{uid()}")
\t\t(property "Reference" "{ref}"
\t\t\t(at {x} {y + 3.81} 0)
\t\t\t(hide yes)
\t\t\t(show_name no)
\t\t\t(do_not_autoplace no)
\t\t\t(effects
\t\t\t\t(font
\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t)
\t\t\t)
\t\t)
\t\t(property "Value" "{value}"
\t\t\t(at {x} {y - 3.81} 0)
\t\t\t(show_name no)
\t\t\t(do_not_autoplace no)
\t\t\t(effects
\t\t\t\t(font
\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t)
\t\t\t)
\t\t)
\t\t(property "Footprint" ""
\t\t\t(at {x} {y} 0)
\t\t\t(hide yes)
\t\t\t(show_name no)
\t\t\t(do_not_autoplace no)
\t\t\t(effects
\t\t\t\t(font
\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t)
\t\t\t)
\t\t)
\t\t(property "Datasheet" ""
\t\t\t(at {x} {y} 0)
\t\t\t(hide yes)
\t\t\t(show_name no)
\t\t\t(do_not_autoplace no)
\t\t\t(effects
\t\t\t\t(font
\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t)
\t\t\t)
\t\t)
\t\t(property "Description" ""
\t\t\t(at {x} {y} 0)
\t\t\t(hide yes)
\t\t\t(show_name no)
\t\t\t(do_not_autoplace no)
\t\t\t(effects
\t\t\t\t(font
\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t)
\t\t\t)
\t\t)
\t\t(pin "1"
\t\t\t(uuid "{uid()}")
\t\t)
\t)"""


def gnd(ref: str, x: float, y: float) -> str:
    return pwr("power:GND", ref, "GND", x, y)


def wire(x1: float, y1: float, x2: float, y2: float) -> str:
    return f"""\t(wire
\t\t(pts
\t\t\t(xy {x1} {y1}) (xy {x2} {y2})
\t\t)
\t\t(stroke
\t\t\t(width 0)
\t\t\t(type default)
\t\t)
\t\t(uuid "{uid()}")
\t)"""


def junction(x: float, y: float) -> str:
    return f"""\t(junction
\t\t(at {x} {y})
\t\t(diameter 0)
\t\t(color 0 0 0 0)
\t\t(uuid "{uid()}")
\t)"""


def glabel(name: str, x: float, y: float, rot: float = 0, shape: str = "input") -> str:
    return f"""\t(global_label "{name}"
\t\t(shape {shape})
\t\t(at {x} {y} {rot})
\t\t(fields_autoplaced yes)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t\t(justify {'right' if rot in (180, 270) else 'left'})
\t\t)
\t\t(uuid "{uid()}")
\t\t(property "Intersheetrefs" "${{INTERSHEET_REFS}}"
\t\t\t(at {x} {y} 0)
\t\t\t(hide yes)
\t\t\t(show_name no)
\t\t\t(do_not_autoplace no)
\t\t\t(effects
\t\t\t\t(font
\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t)
\t\t\t)
\t\t)
\t)"""


def noconn(x: float, y: float) -> str:
    return f"""\t(no_connect
\t\t(at {x} {y})
\t\t(uuid "{uid()}")
\t)"""


def text(msg: str, x: float, y: float) -> str:
    return f"""\t(text "{msg}"
\t\t(exclude_from_sim no)
\t\t(at {x} {y} 0)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t\t(justify left bottom)
\t\t)
\t\t(uuid "{uid()}")
\t)"""


def append_geom(sheet: str, chunk: str) -> str:
    for marker in ("\n\t(sheet_instances\n", "\n\t(embedded_fonts"):
        idx = sheet.rfind(marker)
        if idx > 0:
            return sheet[:idx] + "\n" + chunk + sheet[idx:]
    idx = sheet.rfind("\n)")
    return sheet[:idx] + "\n" + chunk + sheet[idx:]


def build_one(
    *,
    uref: str,
    vin_net: str,
    en_net: str,
    rail: str,
    ox: float,
    oy: float,
    pwr_base: int,
    refs: dict,
    title: str,
) -> str:
    """One clean TPS62130 channel. Lib Y-up => abs=(at_x+px, at_y-py)."""
    ox, oy = snap(ox), snap(oy)

    def pin(px: float, py: float) -> tuple[float, float]:
        return (snap(ox + px), snap(oy - py))

    # IC pins
    vin = pin(0, 12.7)  # top
    gndp = pin(0, -12.7)  # bottom
    en = pin(-10.16, 5.08)
    ss = pin(-10.16, 2.54)
    deff = pin(-10.16, 0)
    fsw = pin(-10.16, -2.54)
    sw = pin(10.16, 5.08)
    vos = pin(10.16, 0)
    fb = pin(10.16, -5.08)
    pg = pin(10.16, -2.54)

    # Left-side support (well clear of IC body)
    # Columns left of IC, spaced 10.16 apart; FSW bypass is further left than Ren
    # bypass | Ren | Css | Cin | Cinb | IC
    ren_x = snap(ox - 40.64)
    css_x = snap(ox - 30.48)
    cin_x = snap(ox - 20.32)
    cinb_x = snap(ox - 12.7)
    bypass_x = snap(ox - 50.8)
    cin_y = snap(vin[1] + 12.7)
    ren_y = snap(en[1] + 3.81)  # top pin on EN
    css_y = snap(ss[1] + 3.81)  # top pin on SS

    # Right-side power path (Device:L/C/R pins at center +/- 3.81)
    # SW -> Lbuck top; Lbuck bottom = VOUT; then Cout / divider / LC
    lx = snap(ox + 30.48)
    lbuck_y = snap(sw[1] + 3.81)  # top pin on SW
    vout_y = snap(sw[1] + 7.62)  # Lbuck bottom
    vout_x = snap(lx + 20.32)

    cout_x = vout_x
    cout_y = snap(vout_y + 10.16)  # top pin of Cout on VOUT via wire to vout_y

    # FB divider column further right
    div_x = snap(vout_x + 15.24)
    rtop_y = snap(vout_y + 3.81)  # top pin on VOUT
    rbot_y = snap(fb[1] + 3.81)  # top pin on FB

    # LC filter: top on VOUT, bottom = rail
    filt_x = snap(vout_x + 35.56)
    lfilt_y = snap(vout_y + 3.81)
    rail_y = snap(vout_y + 7.62)
    rail_x = snap(filt_x + 15.24)
    cfilt_y = snap(rail_y + 10.16)

    gnd_y = snap(max(gndp[1] + 7.62, cin_y + 3.81 + 7.62, rail_y + 25.4))

    parts: list[str] = [
        text(title, ox - 35.56, vin[1] - 10.16),
        tps(uref, ox, oy),
        passive("Device:C", refs["Cin"], "10u", cin_x, cin_y, 0, "Capacitor_SMD:C_0805_2012Metric"),
        passive("Device:C", refs["Cinb"], "100n", cinb_x, cin_y, 0, "Capacitor_SMD:C_0402_1005Metric"),
        passive("Device:R", refs["Ren"], "10k", ren_x, ren_y, 0, "Resistor_SMD:R_0402_1005Metric"),
        passive("Device:C", refs["Css"], "3.3n", css_x, css_y, 0, "Capacitor_SMD:C_0402_1005Metric"),
        passive("Device:L", refs["Lbuck"], "1.5uH", lx, lbuck_y, 0, "Inductor_SMD:L_0805_2012Metric"),
        passive("Device:C", refs["Cout"], "22u", cout_x, cout_y, 0, "Capacitor_SMD:C_0805_2012Metric"),
        passive("Device:R", refs["Rtop"], "105k", div_x, rtop_y, 0, "Resistor_SMD:R_0402_1005Metric"),
        passive("Device:R", refs["Rbot"], "20k", div_x, rbot_y, 0, "Resistor_SMD:R_0402_1005Metric"),
        passive("Device:L", refs["Lfilt"], "1uH", filt_x, lfilt_y, 0, "Inductor_SMD:L_0805_2012Metric"),
        passive("Device:C", refs["Cfilt"], "10u", rail_x, cfilt_y, 0, "Capacitor_SMD:C_0805_2012Metric"),
        # Power
        pwr("power:+5V", f"#PWR{pwr_base}", rail, rail_x, rail_y - 7.62),
        pwr("power:PWR_FLAG", f"#FLG{pwr_base}", "PWR_FLAG", rail_x - 7.62, rail_y - 7.62),
        pwr("power:PWR_FLAG", f"#FLG{pwr_base+1}", "PWR_FLAG", vin[0] - 20.32, vin[1]),
        gnd(f"#PWR{pwr_base+1}", gndp[0], gnd_y),
        gnd(f"#PWR{pwr_base+2}", cin_x, gnd_y),
        gnd(f"#PWR{pwr_base+3}", cinb_x, gnd_y),
        gnd(f"#PWR{pwr_base+4}", ren_x, gnd_y),
        gnd(f"#PWR{pwr_base+5}", css_x, gnd_y),
        gnd(f"#PWR{pwr_base+6}", deff[0] - 12.7, deff[1]),
        gnd(f"#PWR{pwr_base+7}", cout_x, gnd_y),
        gnd(f"#PWR{pwr_base+8}", div_x, gnd_y),
        gnd(f"#PWR{pwr_base+9}", rail_x, gnd_y),
        glabel(vin_net, bypass_x - 5.08, vin[1], 0, "input"),
        glabel(en_net, ren_x - 12.7, en[1], 0, "input"),
        glabel(rail, rail_x + 12.7, rail_y, 0, "output"),
        noconn(pg[0], pg[1]),
    ]

    w: list[str] = []
    j: list[str] = []

    # VIN rail
    w += [
        wire(bypass_x - 5.08, vin[1], vin[0], vin[1]),
        wire(vin[0], vin[1], vin[0] - 20.32, vin[1]),  # PWR_FLAG
        wire(vin[0], vin[1], cin_x, vin[1]),
        wire(cin_x, vin[1], cinb_x, vin[1]),
        wire(cin_x, vin[1], cin_x, cin_y - 3.81),
        wire(cinb_x, vin[1], cinb_x, cin_y - 3.81),
    ]
    j += [junction(vin[0], vin[1]), junction(cin_x, vin[1]), junction(cinb_x, vin[1]), junction(vin[0] - 20.32, vin[1])]

    # FSW to VIN (far-left bypass; must not share Ren/Css/Cin columns)
    w += [
        wire(fsw[0], fsw[1], bypass_x, fsw[1]),
        wire(bypass_x, fsw[1], bypass_x, vin[1]),
        wire(bypass_x, vin[1], vin[0], vin[1]),
    ]
    j += [junction(bypass_x, vin[1])]

    # Cin bottoms -> GND bus
    w += [
        wire(cin_x, cin_y + 3.81, cin_x, gnd_y),
        wire(cinb_x, cin_y + 3.81, cinb_x, gnd_y),
        wire(cin_x, gnd_y, cinb_x, gnd_y),
        wire(cin_x, gnd_y, gndp[0], gnd_y),
        wire(gndp[0], gndp[1], gndp[0], gnd_y),
    ]
    j += [junction(cin_x, gnd_y), junction(gndp[0], gnd_y)]

    # EN + pulldown (Ren top pin = en[1])
    w += [
        wire(ren_x - 12.7, en[1], en[0], en[1]),
        wire(en[0], en[1], ren_x, en[1]),
        wire(ren_x, ren_y + 3.81, ren_x, gnd_y),
    ]
    j += [junction(en[0], en[1]), junction(ren_x, en[1]), junction(ren_x, gnd_y)]

    # SS + Css (Css top pin on ss[1])
    w += [
        wire(ss[0], ss[1], css_x, ss[1]),
        wire(css_x, css_y + 3.81, css_x, gnd_y),
    ]
    j += [junction(css_x, gnd_y)]

    # DEF to GND (horizontal only)
    w += [wire(deff[0], deff[1], deff[0] - 12.7, deff[1])]

    # SW -> Lbuck top pin; Lbuck bottom -> VOUT node
    w += [
        wire(sw[0], sw[1], lx, sw[1]),
        wire(lx, vout_y, vout_x, vout_y),
    ]
    j += [junction(lx, sw[1]), junction(lx, vout_y), junction(vout_x, vout_y)]

    # VOS to VOUT
    w += [
        wire(vos[0], vos[1], vout_x, vos[1]),
        wire(vout_x, vos[1], vout_x, vout_y),
    ]
    j += [junction(vout_x, vos[1])]

    # Cout (top pin may sit below VOUT; stub wire)
    w += [
        wire(vout_x, vout_y, vout_x, cout_y - 3.81),
        wire(vout_x, cout_y + 3.81, vout_x, gnd_y),
    ]
    j += [junction(vout_x, gnd_y)]

    # FB divider: VOUT -- Rtop -- FB -- Rbot -- GND
    w += [
        wire(vout_x, vout_y, div_x, vout_y),
        wire(div_x, rtop_y + 3.81, div_x, fb[1]),
        wire(div_x, fb[1], fb[0], fb[1]),
        wire(div_x, rbot_y + 3.81, div_x, gnd_y),
    ]
    j += [junction(div_x, vout_y), junction(div_x, fb[1]), junction(div_x, gnd_y)]

    # LC filter: VOUT -> Lfilt top; Lfilt bottom -> rail
    w += [
        wire(vout_x, vout_y, filt_x, vout_y),
        wire(filt_x, rail_y, rail_x, rail_y),
        wire(rail_x, rail_y, rail_x + 12.7, rail_y),
        wire(rail_x, rail_y, rail_x, rail_y - 7.62),
        wire(rail_x, rail_y - 7.62, rail_x - 7.62, rail_y - 7.62),
        wire(rail_x, rail_y, rail_x, cfilt_y - 3.81),
        wire(rail_x, cfilt_y + 3.81, rail_x, gnd_y),
        wire(rail_x, gnd_y, vout_x, gnd_y),
    ]
    j += [
        junction(filt_x, vout_y),
        junction(filt_x, rail_y),
        junction(rail_x, rail_y),
        junction(rail_x, rail_y - 7.62),
        junction(rail_x, gnd_y),
    ]

    return "\n".join(parts + w + j)


def main() -> None:
    if not BASELINE.exists():
        raise SystemExit(f"missing baseline {BASELINE}")
    shutil.copyfile(BASELINE, BUS)
    sheet = BUS.read_text()
    sheet = set_paper_a3(sheet)
    sheet = insert_lib(sheet, extract_lib_symbol(BP.read_text(), "Regulator_Switching:TPS62130"))
    # buspower baseline may lack Device:L (no inductors on that sheet before)
    rf_power = ROOT / "RF-power.kicad_sch"
    sheet = insert_lib(sheet, extract_lib_symbol(rf_power.read_text(), "Device:L"))

    # Place both converters below existing DIN/FB content with clear separation.
    # Origins MUST be on the 1.27 mm schematic grid (existing sheet uses that).
    uhf = build_one(
        uref="U14",
        vin_net="+12V_PA_UHF",
        en_net="PA_EN",
        rail="+5V_PA_UHF",
        ox=69.85,   # 55 * 1.27
        oy=219.71,  # 173 * 1.27
        pwr_base=100,
        title="UHF PA buck: TPS62130 12V->5V (105k/20k), EN=PA_EN, LC out +5V_PA_UHF",
        refs={
            "Cin": "C62",
            "Cinb": "C63",
            "Cout": "C64",
            "Css": "C65",
            "Cfilt": "C66",
            "Lbuck": "L17",
            "Lfilt": "L18",
            "Rtop": "R42",
            "Rbot": "R43",
            "Ren": "R44",
        },
    )
    vhf = build_one(
        uref="U15",
        vin_net="+12V_PA_VHF",
        en_net="PA_EN_VHF",
        rail="+5V_PA_VHF",
        ox=250.19,  # 197 * 1.27
        oy=219.71,  # 173 * 1.27
        pwr_base=200,
        title="VHF PA buck: TPS62130 12V->5V (105k/20k), EN=PA_EN_VHF, LC out +5V_PA_VHF",
        refs={
            "Cin": "C67",
            "Cinb": "C68",
            "Cout": "C69",
            "Css": "C70",
            "Cfilt": "C71",
            "Lbuck": "L19",
            "Lfilt": "L20",
            "Rtop": "R46",
            "Rbot": "R47",
            "Ren": "R48",
        },
    )
    sheet = append_geom(sheet, uhf + "\n" + vhf)
    BUS.write_text(sheet)
    print("wrote clean dual buck layout to", BUS)


if __name__ == "__main__":
    main()
