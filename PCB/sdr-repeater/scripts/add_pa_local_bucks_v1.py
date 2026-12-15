#!/usr/bin/env python3
"""Place per-PA TPS62130 12V->5V bucks on buspower; keep RF sheets as loads only.

Restores RF-power / RF-power-vhf from the pre-buck parent of 9fc8eea, re-applies
+5V_PA_UHF / +5V_PA_VHF rail renames on PA loads, and installs U14/U15 (+ support)
on buspower.kicad_sch (FB8/FB9 series from +12V_PA already on that sheet).

Pin absolute position for Regulator_Switching:TPS62130 (KiCad lib Y-up):
  abs = (at_x + px, at_y - py)
"""

from __future__ import annotations

import re
import subprocess
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
BUS = ROOT / "buspower.kicad_sch"
UHF = ROOT / "RF-power.kicad_sch"
VHF = ROOT / "RF-power-vhf.kicad_sch"
BP = ROOT / "backplane-3U" / "fpga-pcie-power.kicad_sch"
PARENT = "9fc8eea^"


def uid() -> str:
    return str(uuid.uuid4())


def git_show(path_in_repo: str) -> str:
    return subprocess.check_output(
        ["git", "show", f"{PARENT}:{path_in_repo}"],
        cwd=REPO,
        text=True,
    )


def extract_lib_symbol(text: str, name: str) -> str:
    idx = text.find(f'(symbol "{name}"')
    if idx < 0:
        raise RuntimeError(f"lib symbol not found: {name}")
    depth = 0
    for i in range(idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[idx : i + 1]
    raise RuntimeError(f"unclosed lib symbol: {name}")


def insert_lib_symbol(sheet: str, lib_sym: str, name: str) -> str:
    if f'(symbol "{name}"' in sheet:
        return sheet
    m = re.search(r"\t\(lib_symbols", sheet)
    if not m:
        raise RuntimeError("no lib_symbols")
    idx = m.start()
    depth = 0
    end = None
    for i in range(idx, len(sheet)):
        if sheet[i] == "(":
            depth += 1
        elif sheet[i] == ")":
            depth -= 1
            if depth == 0:
                end = i
                break
    assert end is not None
    nested = "\n\t\t" + lib_sym.replace("\n", "\n\t")
    return sheet[:end] + nested + "\n\t" + sheet[end:]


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


def make_passive(
    lib_id: str, ref: str, value: str, x: float, y: float, rot: float, footprint: str
) -> str:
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
{prop("Reference", ref, f"{x - 2.54} {y - 1.27} 0")}
{prop("Value", value, f"{x - 2.54} {y + 1.27} 0")}
{prop("Footprint", footprint, f"{x} {y} 0", hide=True, justify=None)}
{prop("Datasheet", "", f"{x} {y} 0", hide=True, justify=None)}
{prop("Description", "", f"{x} {y} 0", hide=True, justify=None)}
\t\t(pin "1"
\t\t\t(uuid "{uid()}")
\t\t)
\t\t(pin "2"
\t\t\t(uuid "{uid()}")
\t\t)
\t)"""


def make_tps(ref: str, x: float, y: float) -> str:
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
{prop("Reference", ref, f"{x - 5.08} {y - 15.24} 0", justify="left")}
{prop("Value", "TPS62130", f"{x - 5.08} {y + 15.24} 0", justify="left")}
{prop("Footprint", "Package_DFN_QFN:VQFN-16-1EP_3x3mm_P0.5mm_EP1.68x1.68mm_ThermalVias", f"{x} {y} 0", hide=True, justify=None)}
{prop("Datasheet", "https://www.ti.com/lit/ds/symlink/tps62130.pdf", f"{x} {y} 0", hide=True, justify=None)}
{prop("Description", "3V-17V 3A Step-Down Converter", f"{x} {y} 0", hide=True, justify=None)}
{prop("MPN", "TPS62130", f"{x} {y} 0", hide=True, justify=None)}
{pins}
\t)"""


def make_pwr(lib_id: str, ref: str, value: str, x: float, y: float) -> str:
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


def make_gnd(ref: str, x: float, y: float) -> str:
    return make_pwr("power:GND", ref, "GND", x, y).replace(
        f"(at {x} {y - 3.81} 0)", f"(at {x - 2.54} {y - 0.254} 0)", 1
    )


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


def globallabel(name: str, x: float, y: float, rot: float = 0, shape: str = "input") -> str:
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


def locallabel(name: str, x: float, y: float, rot: float = 0) -> str:
    return f"""\t(label "{name}"
\t\t(at {x} {y} {rot})
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t\t(justify left)
\t\t)
\t\t(uuid "{uid()}")
\t)"""


def noconn(x: float, y: float) -> str:
    return f"""\t(no_connect
\t\t(at {x} {y})
\t\t(uuid "{uid()}")
\t)"""


def append_before_end(sheet: str, chunk: str) -> str:
    for marker in ("\n\t(sheet_instances\n", "\n\t(embedded_fonts"):
        idx = sheet.rfind(marker)
        if idx > 0:
            return sheet[:idx] + "\n" + chunk + sheet[idx:]
    idx = sheet.rfind("\n)")
    if idx < 0:
        raise RuntimeError("cannot find sheet end")
    return sheet[:idx] + "\n" + chunk + sheet[idx:]


def rewire_pa_rail(sheet: str, x: float, y: float, new_rail: str) -> str:
    pattern = rf'(\(lib_id "power:\+5V"\)\n\t\t\(at {x} {y} 0\)[\s\S]*?\(property "Value" ")\+5V(")'
    sheet2, n = re.subn(pattern, rf"\g<1>{new_rail}\2", sheet, count=1)
    if n != 1:
        raise RuntimeError(f"failed to rewire power at {x},{y} (n={n})")
    return sheet2


def build_buck_block(
    *,
    uref: str,
    rail: str,
    vin_net: str,
    en_net: str,
    ox: float,
    oy: float,
    pwr_base: int,
    refs: dict,
) -> str:
    """Compact TPS62130 + LC filter using local labels to avoid wire shorts."""

    def pin(px: float, py: float) -> tuple[float, float]:
        return (round(ox + px, 2), round(oy - py, 2))

    vin = pin(0, 12.7)  # TOP
    gndp = pin(0, -12.7)  # BOTTOM
    en = pin(-10.16, 5.08)
    ss = pin(-10.16, 2.54)
    deff = pin(-10.16, 0)
    fsw = pin(-10.16, -2.54)
    sw = pin(10.16, 5.08)
    vos = pin(10.16, 0)
    fb = pin(10.16, -5.08)
    pg = pin(10.16, -2.54)

    tag = uref.lower()
    n_sw = f"PA{tag}_SW"
    n_vout = f"PA{tag}_VOUT"
    n_fb = f"PA{tag}_FB"
    n_ss = f"PA{tag}_SS"

    cin_x = vin[0] - 20.32
    cin_y = vin[1] + 7.62
    ren_x = en[0] - 15.24
    ren_y = en[1] + 3.81
    css_x = ss[0] - 15.24
    css_y = ss[1] + 3.81
    lx = sw[0] + 20.32
    lbuck_y = sw[1] + 3.81
    vout_y = sw[1] + 7.62
    r_x = fb[0] + 17.78
    rtop_y = vout_y + 3.81
    rbot_y = fb[1] + 3.81
    cout_x = lx + 12.7
    cout_y = vout_y + 3.81
    filt_x = cout_x + 15.24
    lfilt_y = vout_y + 3.81
    rail_y = vout_y + 7.62
    rail_x = filt_x + 12.7
    cfilt_y = rail_y + 3.81

    parts: list[str] = []
    parts.append(make_tps(uref, ox, oy))
    parts.append(make_passive("Device:C", refs["Cin"], "10u", cin_x, cin_y, 0, "Capacitor_SMD:C_0805_2012Metric"))
    parts.append(make_passive("Device:C", refs["Cinb"], "100n", cin_x + 7.62, cin_y, 0, "Capacitor_SMD:C_0402_1005Metric"))
    parts.append(make_passive("Device:C", refs["Css"], "3.3n", css_x, css_y, 0, "Capacitor_SMD:C_0402_1005Metric"))
    parts.append(make_passive("Device:R", refs["Ren"], "10k", ren_x, ren_y, 0, "Resistor_SMD:R_0402_1005Metric"))
    parts.append(make_passive("Device:L", refs["Lbuck"], "1.5uH", lx, lbuck_y, 0, "Inductor_SMD:L_0805_2012Metric"))
    parts.append(make_passive("Device:C", refs["Cout"], "22u", cout_x, cout_y, 0, "Capacitor_SMD:C_0805_2012Metric"))
    parts.append(make_passive("Device:R", refs["Rtop"], "105k", r_x, rtop_y, 0, "Resistor_SMD:R_0402_1005Metric"))
    parts.append(make_passive("Device:R", refs["Rbot"], "20k", r_x, rbot_y, 0, "Resistor_SMD:R_0402_1005Metric"))
    parts.append(make_passive("Device:L", refs["Lfilt"], "1uH", filt_x, lfilt_y, 0, "Inductor_SMD:L_0805_2012Metric"))
    parts.append(make_passive("Device:C", refs["Cfilt"], "10u", rail_x, cfilt_y, 0, "Capacitor_SMD:C_0805_2012Metric"))

    parts.append(make_pwr("power:+5V", f"#PWR{pwr_base}", rail, rail_x, rail_y - 5.08))
    parts.append(make_pwr("power:PWR_FLAG", f"#FLG{pwr_base}", "PWR_FLAG", rail_x - 5.08, rail_y - 5.08))
    # VIN power flag (FB output is not a power-symbol driven net)
    parts.append(make_pwr("power:PWR_FLAG", f"#FLG{pwr_base + 10}", "PWR_FLAG", vin[0] - 7.62, vin[1]))
    parts.append(make_gnd(f"#PWR{pwr_base+1}", gndp[0], gndp[1] + 5.08))
    parts.append(make_gnd(f"#PWR{pwr_base+2}", cin_x, cin_y + 3.81 + 5.08))
    parts.append(make_gnd(f"#PWR{pwr_base+3}", cin_x + 7.62, cin_y + 3.81 + 5.08))
    parts.append(make_gnd(f"#PWR{pwr_base+4}", css_x, css_y + 3.81 + 5.08))
    parts.append(make_gnd(f"#PWR{pwr_base+5}", ren_x, ren_y + 3.81 + 5.08))
    parts.append(make_gnd(f"#PWR{pwr_base+6}", deff[0] - 7.62, deff[1]))
    parts.append(make_gnd(f"#PWR{pwr_base+7}", r_x, rbot_y + 3.81 + 5.08))
    parts.append(make_gnd(f"#PWR{pwr_base+8}", cout_x, cout_y + 3.81 + 5.08))
    parts.append(make_gnd(f"#PWR{pwr_base+9}", rail_x, cfilt_y + 3.81 + 5.08))

    parts.append(globallabel(vin_net, vin[0] - 12.7, vin[1], 0, "input"))
    parts.append(globallabel(en_net, en[0] - 12.7, en[1], 0, "input"))
    parts.append(globallabel(rail, rail_x + 7.62, rail_y, 0, "output"))
    # Labels sit exactly on pins / passive pads (offsets caused dangling ERC)
    parts.append(locallabel(n_sw, sw[0], sw[1], 0))
    parts.append(locallabel(n_vout, vos[0], vos[1], 0))
    parts.append(locallabel(n_vout, lx, vout_y, 180))
    parts.append(locallabel(n_vout, cout_x, vout_y, 0))
    parts.append(locallabel(n_vout, filt_x, vout_y, 0))
    parts.append(locallabel(n_vout, r_x, vout_y, 0))
    parts.append(locallabel(n_fb, fb[0], fb[1], 0))
    parts.append(locallabel(n_fb, r_x, fb[1], 180))
    parts.append(locallabel(n_ss, ss[0], ss[1], 180))
    parts.append(locallabel(n_ss, css_x, ss[1], 0))
    parts.append(noconn(pg[0], pg[1]))

    w: list[str] = []
    j: list[str] = []

    w += [
        wire(vin[0] - 12.7, vin[1], vin[0], vin[1]),
        wire(vin[0], vin[1], cin_x, vin[1]),
        wire(vin[0], vin[1], vin[0] - 7.62, vin[1]),
        wire(cin_x, vin[1], cin_x + 7.62, vin[1]),
        wire(cin_x, vin[1], cin_x, cin_y - 3.81),
        wire(cin_x + 7.62, vin[1], cin_x + 7.62, cin_y - 3.81),
    ]
    j += [junction(vin[0], vin[1]), junction(cin_x, vin[1]), junction(cin_x + 7.62, vin[1])]
    w += [
        wire(cin_x, cin_y + 3.81, cin_x, cin_y + 3.81 + 5.08),
        wire(cin_x + 7.62, cin_y + 3.81, cin_x + 7.62, cin_y + 3.81 + 5.08),
    ]

    # FSW to VIN: left around EN column (do not cross EN/SS column)
    bypass = en[0] - 25.4
    w += [
        wire(fsw[0], fsw[1], bypass, fsw[1]),
        wire(bypass, fsw[1], bypass, vin[1]),
        wire(bypass, vin[1], vin[0], vin[1]),
    ]
    j += [junction(bypass, vin[1])]

    w += [
        wire(en[0] - 12.7, en[1], en[0], en[1]),
        wire(en[0], en[1], ren_x, en[1]),
        wire(ren_x, ren_y + 3.81, ren_x, ren_y + 3.81 + 5.08),
    ]
    j += [junction(en[0], en[1]), junction(ren_x, en[1])]

    # SS pin -- Css top; Css bottom -- GND
    w += [
        wire(ss[0], ss[1], css_x, ss[1]),
        wire(css_x, css_y + 3.81, css_x, css_y + 3.81 + 5.08),
        wire(deff[0], deff[1], deff[0] - 7.62, deff[1]),
        wire(gndp[0], gndp[1], gndp[0], gndp[1] + 5.08),
        wire(sw[0], sw[1], lx, sw[1]),
        # VOS to VOUT node under buck L
        wire(vos[0], vos[1], vos[0], vout_y),
        wire(vos[0], vout_y, lx, vout_y),
        wire(cout_x, cout_y + 3.81, cout_x, cout_y + 3.81 + 5.08),
        # FB pin to divider mid
        wire(fb[0], fb[1], r_x, fb[1]),
        wire(r_x, rtop_y + 3.81, r_x, fb[1]),
        wire(r_x, rbot_y + 3.81, r_x, rbot_y + 3.81 + 5.08),
        wire(filt_x, rail_y, rail_x, rail_y),
        wire(rail_x, rail_y, rail_x + 7.62, rail_y),
        wire(rail_x, rail_y, rail_x, rail_y - 5.08),
        wire(rail_x, rail_y - 5.08, rail_x - 5.08, rail_y - 5.08),
        wire(rail_x, cfilt_y + 3.81, rail_x, cfilt_y + 3.81 + 5.08),
    ]
    j += [
        junction(rail_x, rail_y),
        junction(rail_x, rail_y - 5.08),
        junction(lx, vout_y),
        junction(r_x, fb[1]),
        junction(css_x, ss[1]),
    ]

    note = f"""\t(text "{uref} TPS62130 12V->5V (105k/20k); EN={en_net}; LC->{rail}"
\t\t(exclude_from_sim no)
\t\t(at {ox - 7.62} {vin[1] - 5.08} 0)
\t\t(effects
\t\t\t(font
\t\t\t\t(size 1.27 1.27)
\t\t\t)
\t\t\t(justify left bottom)
\t\t)
\t\t(uuid "{uid()}")
\t)"""

    return "\n".join(parts + w + j + [note])


def ensure_buspower_fb_split(bus: str) -> str:
    """Idempotent FB8/FB9 series split from +12V_PA (kept from prior commit)."""
    if "+12V_PA_UHF" in bus and 'global_label "+12V_PA"' in bus:
        return bus

    def drop_label(m: re.Match) -> str:
        name = m.group(1)
        x, y = float(m.group(2)), float(m.group(3))
        if name.lower() == "12v" and 145 <= x <= 152 and 120 <= y <= 145:
            return ""
        return m.group(0)

    bus = re.sub(
        r'\t\(label "([^"]+)"\n\t\t\(at ([0-9.]+) ([0-9.]+) [0-9.]+\)\n\t\t\(effects\n\t\t\t\(font\n\t\t\t\t\(size 1\.27 1\.27\)\n\t\t\t\)\n\t\t\t\(justify [^\)]+\)\n\t\t\)\n\t\t\(uuid "[^"]+"\)\n\t\)\n?',
        drop_label,
        bus,
    )
    bus = bus.replace(
        '(global_label "+12V_PA"\n\t\t(shape input)\n\t\t(at 147.32 143.51 270)',
        '(global_label "+12V_PA_UHF"\n\t\t(shape output)\n\t\t(at 147.32 143.51 270)',
        1,
    )
    bus = bus.replace(
        '(global_label "+12V_PA_RET"\n\t\t(shape input)\n\t\t(at 149.86 143.51 270)',
        '(global_label "+12V_PA_VHF"\n\t\t(shape output)\n\t\t(at 149.86 143.51 270)',
        1,
    )
    if 'global_label "+12V_PA"\n\t\t(shape input)\n\t\t(at 147.32 124.46' not in bus:
        extra = "\n".join(
            [
                globallabel("+12V_PA", 147.32, 124.46, 270, shape="input"),
                globallabel("+12V_PA", 149.86, 124.46, 270, shape="input"),
                wire(147.32, 124.46, 149.86, 124.46),
                junction(147.32, 124.46),
                junction(149.86, 124.46),
            ]
        )
        bus = append_before_end(bus, extra)
    return bus


def main() -> None:
    bp = BP.read_text()
    tps_lib = extract_lib_symbol(bp, "Regulator_Switching:TPS62130")
    l_lib = extract_lib_symbol(bp, "Device:L")

    # 1) Restore RF sheets (loads only) and rename PA rails
    uhf = git_show("PCB/sdr-repeater/RF-power.kicad_sch")
    vhf = git_show("PCB/sdr-repeater/RF-power-vhf.kicad_sch")
    uhf = rewire_pa_rail(uhf, 162.56, 73.66, "+5V_PA_UHF")
    vhf = rewire_pa_rail(vhf, 162.56, 73.66, "+5V_PA_VHF")
    UHF.write_text(uhf)
    VHF.write_text(vhf)
    print("restored+renamed", UHF)
    print("restored+renamed", VHF)

    # 2) buspower: keep FB split, add both bucks
    bus = BUS.read_text()
    bus = ensure_buspower_fb_split(bus)
    if 'Reference" "U14"' in bus or 'Reference" "U15"' in bus:
        raise SystemExit("buspower already has U14/U15; restore before re-running")

    bus = insert_lib_symbol(bus, tps_lib, "Regulator_Switching:TPS62130")
    bus = insert_lib_symbol(bus, l_lib, "Device:L")

    # Place both bucks in free lower band of A4 buspower sheet
    uhf_block = build_buck_block(
        uref="U14",
        rail="+5V_PA_UHF",
        vin_net="+12V_PA_UHF",
        en_net="PA_EN",
        ox=55.88,
        oy=175.26,
        pwr_base=300,
        refs={
            "Lbuck": "L17",
            "Lfilt": "L18",
            "Cin": "C62",
            "Cinb": "C63",
            "Cout": "C64",
            "Css": "C65",
            "Cfilt": "C66",
            "Rtop": "R42",
            "Rbot": "R43",
            "Ren": "R44",
        },
    )
    vhf_block = build_buck_block(
        uref="U15",
        rail="+5V_PA_VHF",
        vin_net="+12V_PA_VHF",
        en_net="PA_EN_VHF",
        ox=175.26,
        oy=175.26,
        pwr_base=400,
        refs={
            "Lbuck": "L19",
            "Lfilt": "L20",
            "Cin": "C67",
            "Cinb": "C68",
            "Cout": "C69",
            "Css": "C70",
            "Cfilt": "C71",
            "Rtop": "R46",
            "Rbot": "R47",
            "Ren": "R48",
        },
    )
    bus = append_before_end(bus, uhf_block + "\n" + vhf_block)
    BUS.write_text(bus)
    print("updated", BUS)


if __name__ == "__main__":
    main()
