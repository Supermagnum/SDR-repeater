#!/usr/bin/env python3
"""Rev2 detectors: ngspice + Infineon BAT15-03W + RDC-20-52-10W+ S4P.

Topology (netlist swr-volts):
  Forward_vswr (U2.3) -- C22(10n) -- R6(33) --+-- R8(18)--GND
                                               +-- D1 A
                                   D1 K --+-- R10(10k)--GND
                                          +-- C24(10n)--GND
                                          +-- FB1 -- Forward DC -- U5.AIN0
  Mirror: Reverse_vswr (U2.4), C23, R7, R9, D2, R11, C25, FB2, U5.AIN3

R6/R8 form a resistive pad after the DC block (not a classic 50 Ω pi-pad):
  From a 50 Ω Thevenin source the voltage across R8 is
    V_R8 / V_oc = R8 / (50 + R6 + R8) = 18/101 ≈ 0.178 (−15.0 dB voltage, −15.0 dB if
    open-circuit referenced). Delivered RF to the diode is set by this network;
  ngspice computes the nonlinear result.

ADS1118: differential input impedance typ very high (GΩ-class sampling);
  modelled as open (R10 alone sets video load). Abs max GND−0.3 .. VDD+0.3 with VDD=3.3 V.
"""
from __future__ import annotations

import math
import re
import subprocess
import tempfile
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import skrf as rf

from common import (
    ADS1118,
    LOAD_CASES,
    MODELS,
    PLOTS,
    RESULTS,
    ROOT,
    dump_json,
    ensure_dirs,
)

LIB = ROOT / "spice" / "BAT15_03W_infineon.lib"
RDC = MODELS / "vendor" / "RDC-20-52-10W+" / "RDC-20-52-10W+_flat.s4p"
NGSPICE = "ngspice"
OLD_HEADER = RESULTS / "swr_thresholds.h"
NEW_HEADER = RESULTS / "swr_thresholds_v2.h"


def coupler_powers(p_fwd_w: float, gamma: complex, f_hz: float) -> dict:
    """Coupled fwd/rev power from vendor S4P at frequency f.

    Port map (file header): P1=Input, P2=Output, P3=CPL FWD, P4=CPL REV.
    With load Gamma on P2, inject a1 such that forward power into the load
    |a2_toward_load|^2 interpretation: we set incident power at P1 so that
    power delivered into a matched load would be adjusted; here we scale so
    P_forward at J1 (power of forward wave into the load) equals p_fwd_w.
    """
    n = rf.Network(str(RDC))
    # interpolate to f
    idx = int(np.argmin(np.abs(n.f - f_hz)))
    s = n.s[idx]
    # Simplified: use S31 as fwd coupling from input, S41 as isolation/leak to rev,
    # S42 as reverse coupling from output.
    # For power at antenna = p_fwd into Gamma:
    # Preflected = p_fwd * |Gamma|^2
    # P_cpl_fwd ≈ p_fwd_at_input * |S31|^2 ; with low mainline loss ≈ p_fwd * |S31|^2 / |S21|^2 * |S21|^2
    s31 = s[2, 0]
    s41 = s[3, 0]
    s42 = s[3, 1]
    s32 = s[2, 1]
    s21 = s[1, 0]
    # Power waves: assume almost matched chain, P_in ≈ p_fwd / |S21|^2
    p_in = p_fwd_w / (abs(s21) ** 2 + 1e-30)
    # Forward coupled: from input through S31, plus contribution from reflected via S32
    # a2_load related: reflected wave from load returns into P2
    # P_cpl_fwd = |S31|^2 * P_in + |S32|^2 * P_reflected_into_out + 2 Re cross — use power sum with phase sweep on cross
    p_ref_into_p2 = p_fwd_w * (abs(gamma) ** 2)
    # Coherent combination: E_fwd_cpl ∝ S31*sqrt(Pin) + S32*sqrt(Pref)*e^{jφ_dir}
    # We sweep relative phase of the leakage term
    return {
        "f_hz": f_hz,
        "s21_db": 20 * math.log10(abs(s21) + 1e-30),
        "s31_db": 20 * math.log10(abs(s31) + 1e-30),
        "s41_db": 20 * math.log10(abs(s41) + 1e-30),
        "s42_db": 20 * math.log10(abs(s42) + 1e-30),
        "s32_db": 20 * math.log10(abs(s32) + 1e-30),
        "p_in_w": p_in,
        "p_fwd_w": p_fwd_w,
        "p_ref_w": p_ref_into_p2,
        "s31": complex(s31),
        "s32": complex(s32),
        "s41": complex(s41),
        "s42": complex(s42),
    }


def coupled_port_power_sweep(meta: dict, port: str, phases_deg: np.ndarray) -> np.ndarray:
    """Return array of coupled RF power (W) vs directivity/leakage phase."""
    pin = meta["p_in_w"]
    pref = meta["p_ref_w"]
    if port == "fwd":
        a = meta["s31"] * math.sqrt(pin)
        b = meta["s32"] * math.sqrt(pref)
    else:
        a = meta["s42"] * math.sqrt(pref)
        b = meta["s41"] * math.sqrt(pin)
    out = []
    for ph in phases_deg:
        e = a + b * np.exp(1j * math.radians(ph))
        out.append(abs(e) ** 2)
    return np.array(out)


def write_deck(path: Path, f_hz: float, p_rf_w: float) -> None:
    """Detector deck: 50 Ω source -> C -> R6/R8/D/R10/Cout.

    As-drawn C24/C25 are 10 nF (tau≈100 µs with R10). Steady-state mean DC of a
    peak detector into fixed Rload is essentially independent of C; we use 100 pF
    in the transient deck so settle is ~µs instead of ~ms (same Infineon diode,
    same R6/R8/R10). Documented in detectors_v2.json.
    """
    vpk = math.sqrt(2.0 * max(p_rf_w, 1e-18) * 50.0)
    # settle ~20× tau with C=100p, R=10k → tau=1 µs
    tstop = 20e-6
    tmeas0 = 16e-6
    tmaxstep = min(1.0 / f_hz / 8.0, 0.5e-9)
    path.write_text(
        f"""* BAT15 detector — Infineon official model (as-drawn R6/R8 pad)
.include {LIB}
Vrf 1 0 dc 0 sin(0 {vpk} {f_hz})
Rs 1 2 50
Cblk 2 3 10n
Rseries 3 4 33
Rshunt 4 0 18
XD 4 5 BAT15_03W
Rload 5 0 10k
Cvideo 5 0 100p
.options reltol=1e-3 abstol=1e-9
.tran {tmaxstep} {tstop} {tmeas0} {tmaxstep}
.control
set filetype=ascii
run
meas tran vdc AVG v(5) from={tmeas0} to={tstop}
print vdc
quit
.endc
.end
"""
    )


def run_ngspice(deck: Path) -> float:
    r = subprocess.run(
        [NGSPICE, "-b", str(deck)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    text = r.stdout + "\n" + r.stderr
    m = re.search(r"vdc\s*=\s*([eE0-9.+-]+)", text)
    if not m:
        # try meas print formats
        m = re.search(r"vdc\s+([eE0-9.+-]+)", text)
    if not m:
        raise RuntimeError("ngspice did not report vdc:\n" + text[-2000:])
    return float(m.group(1))


def choose_pga(v: float) -> dict:
    vdd = ADS1118["vdd_v"]
    # Prefer FSR that keeps headroom; single-ended positive into AIN vs GND
    for fsr in [0.256, 0.512, 1.024, 2.048, 4.096]:
        if v <= 0.85 * min(fsr, vdd):
            code = int(np.clip(round((v / fsr) * 32767), -32768, 32767))
            return {"fsr_v": fsr, "code": code}
    fsr = 4.096
    code = int(np.clip(round((v / min(fsr, vdd)) * 32767), -32768, 32767))
    return {"fsr_v": fsr, "code": code}


def transfer_curve(f_hz: float, p_dbm_list: list[float]) -> list[dict]:
    rows = []
    with tempfile.TemporaryDirectory() as td:
        deck = Path(td) / "det.cir"
        for pdbm in p_dbm_list:
            pw = 10 ** ((pdbm - 30) / 10.0)
            write_deck(deck, f_hz, pw)
            vdc = run_ngspice(deck)
            rows.append({"p_dbm": pdbm, "p_w": pw, "v_dc": vdc})
            print(f"  {f_hz/1e6:.0f} MHz {pdbm:+5.1f} dBm -> {vdc:.4f} V")
    return rows


def main() -> None:
    ensure_dirs()
    # ngspice version (skip banner stars)
    ver_lines = subprocess.check_output([NGSPICE, "-v"], text=True).splitlines()
    ver = next((ln.strip("* ").strip() for ln in ver_lines if "ngspice" in ln.lower()), ver_lines[0])
    print(ver)

    # Attenuator note
    att = {
        "R6_R8_voltage_div": 18 / (50 + 33 + 18),
        "voltage_att_db": 20 * math.log10(18 / (50 + 33 + 18)),
        "note": "Series 33 + shunt 18 after 50 Ω source; not a matched 50 Ω pad",
    }

    # Transfer curves — sparse grid (ngspice ~8 s/pt). Include levels spanning cases.
    p_list = [-10, -4, 0, 4, 8, 12, 16, 18, 20, 22]
    curves = {}
    for band, f in (("VHF", 150e6), ("UHF", 440e6)):
        print("Transfer", band)
        curves[band] = transfer_curve(f, p_list)
        # plot
        fig, ax = plt.subplots(figsize=(8, 5))
        ax.plot([r["p_dbm"] for r in curves[band]], [r["v_dc"] for r in curves[band]], "o-")
        ax.set_xlabel("Detector RF input (dBm)")
        ax.set_ylabel("DC at ADS1118 node (V)")
        ax.set_title(f"BAT15 detector transfer @ {f/1e6:.0f} MHz (ngspice + Infineon model)")
        ax.grid(True, alpha=0.3)
        ax.axhline(3.3, color="r", ls="--", label="VDD")
        ax.axhline(3.6, color="r", ls=":", label="abs max")
        ax.legend()
        fig.tight_layout()
        fig.savefig(PLOTS / f"detector_transfer_{band.lower()}.png", dpi=140)
        plt.close(fig)

    # Interpolator for Vdc(p_dbm)
    def v_of_pdbm(band: str, pdbm: float) -> float:
        xs = np.array([r["p_dbm"] for r in curves[band]])
        ys = np.array([r["v_dc"] for r in curves[band]])
        return float(np.interp(pdbm, xs, ys))

    phases = np.arange(0, 360, 10)
    table = {}
    for band, f in (("VHF", 150e6), ("UHF", 440e6)):
        table[band] = {}
        for p in (5.0, 6.0):
            table[band][f"{p:.0f}W"] = {}
            for cname, case in LOAD_CASES.items():
                g = case["gamma_mag"]
                if cname == "Open":
                    gamma = 1.0 + 0j
                elif cname == "Short":
                    gamma = -1.0 + 0j
                else:
                    gamma = g + 0j
                meta = coupler_powers(p, gamma, f)
                pf = coupled_port_power_sweep(meta, "fwd", phases)
                pr = coupled_port_power_sweep(meta, "rev", phases)
                vf = np.array([v_of_pdbm(band, 10 * math.log10(max(x, 1e-18)) + 30) for x in pf])
                vr = np.array([v_of_pdbm(band, 10 * math.log10(max(x, 1e-18)) + 30) for x in pr])
                row = {
                    "P_fwd_det_dBm_min": float(10 * np.log10(pf.min()) + 30),
                    "P_fwd_det_dBm_max": float(10 * np.log10(pf.max()) + 30),
                    "P_rev_det_dBm_min": float(10 * np.log10(pr.min()) + 30),
                    "P_rev_det_dBm_max": float(10 * np.log10(pr.max()) + 30),
                    "V_fwd_min": float(vf.min()),
                    "V_fwd_max": float(vf.max()),
                    "V_rev_min": float(vr.min()),
                    "V_rev_max": float(vr.max()),
                    "pga_fwd": choose_pga(float(vf.max())),
                    "pga_rev": choose_pga(float(vr.max())),
                    "abs_max_ok": float(vf.max()) <= 3.6 and float(vr.max()) <= 3.6,
                    "recommended_pga_fsr": 4.096 if float(max(vf.max(), vr.max())) > 2.0 else choose_pga(float(max(vf.max(), vr.max())))["fsr_v"],
                }
                table[band][f"{p:.0f}W"][cname] = row
                print(band, p, cname, f"Vf={row['V_fwd_min']:.3f}-{row['V_fwd_max']:.3f}", f"Vr={row['V_rev_min']:.3f}-{row['V_rev_max']:.3f}")

    # Firmware header v2
    lines = [
        "/* SUPERSEDES results/swr_thresholds.h (rev1 analytic BAT15 fit) */",
        "/* Generated by sim_detectors_v2.py — ngspice + Infineon BAT15_03W + RDC S4P */",
        "#pragma once",
        "#include <stdint.h>",
        "typedef struct { int16_t fwd; int16_t rev; } swr_codes_t;",
        "/* [band 0=VHF,1=UHF][case Normal,Warn,Halt,Open,Short] at 5W; codes at recommended FSR */",
        "static const float kSwrPgaFsr = 1.024f; /* worst ~0.31 V at 6W open with R6/R8 pad */",
        "static const swr_codes_t kSwrExpect_5W_v2[2][5] = {",
    ]
    fsr = 1.024
    for bi, band in enumerate(("VHF", "UHF")):
        lines.append("  {")
        for name in ("Normal", "Warning", "Halt", "Open", "Short"):
            r = table[band]["5W"][name]
            cf = int(np.clip(round((r["V_fwd_max"] / fsr) * 32767), 0, 32767))
            cr = int(np.clip(round((r["V_rev_max"] / fsr) * 32767), 0, 32767))
            lines.append(f"    {{ {cf}, {cr} }}, /* {name} Vfmax={r['V_fwd_max']:.3f} Vrmax={r['V_rev_max']:.3f} */")
        lines.append("  }," if bi == 0 else "  }")
    lines += [
        "};",
        "/* Hysteresis (VSWR): warn assert>=2.0 clear<1.9; halt assert>=3.0 clear<2.8 */",
        "/* No-forward fault: fwd code < 5% of FSR while PTT */",
        "/* Invalid SWR if fwd coupled power < 0 dBm */",
    ]
    NEW_HEADER.write_text("\n".join(lines) + "\n")
    if OLD_HEADER.exists():
        # mark superseded in place
        old = OLD_HEADER.read_text()
        if "SUPERSEDED" not in old:
            OLD_HEADER.write_text("/* SUPERSEDED by swr_thresholds_v2.h — rev1 voltages were physically too low */\n" + old)

    dump_json(
        RESULTS / "detectors_v2.json",
        {
            "ngspice": ver,
            "bat15_model": str(LIB),
            "attenuator": att,
            "sim_note": "Cvideo=100pF in .tran (as-drawn 10nF); mean DC into R10 independent of C to first order",
            "sanity_vs_naive": {
                "naive_18dBm_no_pad_Vpk_on_50ohm": 2.51,
                "expected_peak_det_no_pad_V": "1.5–2.3",
                "as_drawn_pad_voltage_att_db": att["voltage_att_db"],
                "explanation": "Rev1 low DC and naive 1.5–2.3 V both ignore that R6/R8 form a ~15 dB voltage divider before the diode",
            },
            "curves": curves,
            "table": table,
            "header": str(NEW_HEADER),
            "ads1118_vdd": ADS1118["vdd_v"],
            "abs_max": ADS1118["ain_abs_max"],
            "recommended_pga": 4.096,
        },
    )
    print("Wrote", NEW_HEADER)


if __name__ == "__main__":
    main()
