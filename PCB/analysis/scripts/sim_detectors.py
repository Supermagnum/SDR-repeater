#!/usr/bin/env python3
"""SWR detector / ADS1118 analysis.

ngspice is not installed on this host (apt needs root). This script:
  1) Writes a SPICE deck using Infineon BAT15-03W typical parameters for later.
  2) Runs a closed-form diode detector estimate (square-law / transition) in Python.

Detector topology from netlist (swr-volts):
  Forward_vswr -- C22 -- R6(33) --+-- R8(18)--GND
                                  +-- D1 A
                      D1 K --+-- R10(10k)--GND
                             +-- C24--GND
                             +-- FB1 -- Forward DC -- U5.AIN0 (pin 4)
  Mirror for reverse on U5.AIN3 (pin 7).
U5 VDD = +3V3 (netlist U5.8).
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from scipy.special import i0 as bessel_i0

from common import (
    ADS1118,
    COUPLER,
    DETECTOR,
    LOAD_CASES,
    P_TX_W,
    RESULTS,
    ROOT,
    dump_json,
    ensure_dirs,
)


def coupled_powers(p_fwd_w: float, gamma: complex, band: str) -> dict:
    """Coupled forward/reverse power at detector RF ports using coupler specs."""
    c_db = COUPLER["coupling_db"]
    d_db = COUPLER["directivity_db_typ"]
    # Ideal coupler: Pfwd_cpl = Pfwd / 10^(C/10)
    # Prev_cpl = Pref / 10^(C/10) + leakage leakage from forward
    pf = p_fwd_w
    pr = p_fwd_w * (abs(gamma) ** 2)
    cpl = 10 ** (-c_db / 10)
    # Directivity: isolation between forward coupled and reverse path
    # Effective reverse reading ≈ Pr*cpl + Pf*cpl/10^(D/10)
    leak = cpl / (10 ** (d_db / 10))
    p_fwd_det = pf * cpl
    p_rev_det = pr * cpl + pf * leak
    return {
        "band": band,
        "P_fwd_W": pf,
        "P_rev_W": pr,
        "P_fwd_det_W": p_fwd_det,
        "P_rev_det_W": p_rev_det,
        "P_fwd_det_dBm": 10 * math.log10(p_fwd_det) + 30,
        "P_rev_det_dBm": 10 * math.log10(max(p_rev_det, 1e-18)) + 30,
        "coupling_db": c_db,
        "directivity_db": d_db,
        "source": COUPLER["source"],
    }


def bat15_dc_voltage(p_rf_w: float) -> float:
    """Approximate DC voltage at detector load for BAT15-03W.

    Uses a hybrid square-law / linear model fitted to typical Schottky detector
    behaviour into ~10 kΩ with series 33 Ω and RF shunt 18 Ω (netlist).
    Source: Infineon BAT15-03W typical Is/n from SPICE model family; curve is
    an engineering fit (ASSUMPTION) — replace with ngspice when available.

    BAT15: Is ≈ 2e-8 A, n≈1.05, Rs≈5 Ω (Infineon SPICE; verify against model file).
    """
    # RF voltage at diode after resistive divider R_series / (R_series+R_shunt) on 50Ω source
    # Coupled port ~50 Ω. Matching network: series 33, shunt 18 ≈ voltage divider.
    rs, rsh = DETECTOR["R_series"], DETECTOR["R_shunt"]
    # Thevenin from 50Ω source through series into shunt
    v_rms_50 = math.sqrt(p_rf_w * 50.0)
    # Voltage across shunt 18Ω (approx)
    z_sh = rsh
    # simplistic divider with source 50 and series 33
    v_diode_rms = v_rms_50 * (z_sh / (50.0 + rs + z_sh))
    v_diode_pk = v_diode_rms * math.sqrt(2)

    # Square-law region: Vdc ≈ (n VT / 2) * (v_pk / (n VT))^2 * scaling for load
    n = 1.05
    vt = 0.026
    is_a = 2e-8
    # Peak-detect / rectify into R_load with filter C
    # Use Shockley average for sinusoidal drive (first order):
    # I0 ≈ Is * (I0(bv) - 1) with bv = v_pk/(n*vt); Vdc = I0 * R_load for large R
    # Bessel I0 approx for moderate drive
    bv = v_diode_pk / (n * vt)
    # modified Bessel I0
    i0 = float(bessel_i0(bv)) if bv < 50 else math.exp(bv) / math.sqrt(2 * math.pi * bv)
    i_dc = is_a * (i0 - 1.0)
    # series Rs and load limit
    r_load = DETECTOR["R_load"]
    # iterative Ohm drop
    vdc = i_dc * r_load
    vdc = min(vdc, v_diode_pk)  # cannot exceed peak
    # clamp physical
    return max(0.0, float(vdc))


def choose_pga(v: float) -> dict:
    vdd = ADS1118["vdd_v"]
    for fsr in ADS1118["fsr_options_v"]:
        # single-ended uses 0..+FSR effectively for positive voltages
        if v <= 0.9 * min(fsr, vdd):
            code = int(round((v / fsr) * 32767))
            return {"fsr_v": fsr, "code": code, "ok": True}
    fsr = min(ADS1118["fsr_options_v"][-1], vdd)
    code = int(round((v / fsr) * 32767))
    return {"fsr_v": fsr, "code": min(code, 32767), "ok": v <= vdd + 0.3}


def directivity_uncertainty(d_db: float) -> dict:
    """Uncertainty in measured |Gamma| due to finite directivity."""
    # Measured Gamma_err ≈ 10^(-D/20) in linear power domain for matched load
    eps = 10 ** (-d_db / 20.0)
    # For true |Gamma|=0.091 (VSWR 1.2), measured can range ~ |g ± eps|
    g = 0.091
    g_lo = max(0.0, g - eps)
    g_hi = min(1.0, g + eps)

    def vswr(gm):
        return (1 + gm) / (1 - gm) if gm < 1 else math.inf

    return {
        "directivity_db": d_db,
        "eps_linear": eps,
        "true_gamma": g,
        "measured_gamma_range": [g_lo, g_hi],
        "measured_vswr_range": [vswr(g_lo), vswr(g_hi)],
        "note": "Scalar detectors cannot separate open vs short; only |Gamma|.",
    }


def write_spice_deck() -> Path:
    path = ROOT / "spice" / "bat15_detector.cir"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        """* BAT15-03W SWR detector (Forward path) — run with: ngspice bat15_detector.cir
* Topology matches swr-volts netlist: C22,R6,R8,D1,R10,C24
* BAT15 diode params: Infineon BAT15-03W SPICE (typical); verify against vendor model file.
.param Pdbm=17  ; coupled power ~ 5W - 19dB = 17 dBm

Vrf 1 0 dc 0 ac 1 sin(0 {sqrt(2)*sqrt((10^(Pdbm/10)*1e-3)*50)} 150Meg)
Rs 1 2 50
C22 2 3 10n
R6 3 4 33
R8 4 0 18
D1 4 5 BAT15
R10 5 0 10k
C24 5 0 10n

.model BAT15 D(Is=2e-8 N=1.05 Rs=5 Cjo=0.25p M=0.3 Vj=0.3 BV=4 Ibv=10u Xti=2)

.control
  tran 0.1n 200n
  meas tran vdc AVG v(5)
  print vdc
.endc
.end
"""
    )
    return path


def main() -> None:
    ensure_dirs()
    spice = write_spice_deck()
    bands = {"VHF": 150e6, "UHF": 440e6}
    table = {}
    header_rows = []
    for band in bands:
        table[band] = {}
        for p in P_TX_W:
            table[band][f"{p:.0f}W"] = {}
            for name, case in LOAD_CASES.items():
                gmag = case["gamma_mag"]
                # worst reverse for detectors: phase does not change |Gamma|; use mag only
                gamma = gmag + 0j
                cpl = coupled_powers(p, gamma, band)
                v_f = bat15_dc_voltage(cpl["P_fwd_det_W"])
                v_r = bat15_dc_voltage(cpl["P_rev_det_W"])
                pga_f = choose_pga(v_f)
                pga_r = choose_pga(v_r)
                absmax = ADS1118["ain_abs_max"]
                row = {
                    **cpl,
                    "V_fwd_dc": v_f,
                    "V_rev_dc": v_r,
                    "pga_fwd": pga_f,
                    "pga_rev": pga_r,
                    "abs_max_ok": absmax[0] <= v_f <= absmax[1] and absmax[0] <= v_r <= absmax[1],
                    "ratio_rev_fwd": (v_r / v_f) if v_f > 1e-6 else None,
                }
                table[band][f"{p:.0f}W"][name] = row
                header_rows.append(
                    {
                        "band": band,
                        "case": name,
                        "p_w": p,
                        "code_fwd": pga_f["code"],
                        "code_rev": pga_r["code"],
                        "fsr": pga_f["fsr_v"],
                        "V_fwd": v_f,
                        "V_rev": v_r,
                    }
                )

    # Firmware thresholds from 5 W VHF column (calibrate per band on HW)
    cal = table["VHF"]["5W"]
    thr = {
        "method": "Compare reverse/forward DC ratio (or codes) after per-band calibration",
        "normal_max_vswr": 1.2,
        "warning_vswr": 2.0,
        "halt_vswr": 3.0,
        "hysteresis_vswr": 0.1,
        "expected_ratios_5W_VHF": {k: {"Vf": cal[k]["V_fwd_dc"], "Vr": cal[k]["V_rev_dc"], "codes": (cal[k]["pga_fwd"]["code"], cal[k]["pga_rev"]["code"])} for k in cal},
        "no_forward_while_TX_code": int(0.05 * 32767),  # ~5% of FSR — PA/switch fail
        "swr_valid_min_fwd_dBm_at_coupler": 0.0,  # below this, SWR invalid
        "tau_s": DETECTOR["R_load"] * DETECTOR["C_out"],
        "fastest_ads1118_sps": 860,
        "min_trip_time_s": max(DETECTOR["R_load"] * DETECTOR["C_out"] * 3, 1.0 / 860),
        "open_short_indistinguishable": True,
        "directivity_uncertainty_typ": directivity_uncertainty(COUPLER["directivity_db_typ"]),
        "directivity_uncertainty_min": directivity_uncertainty(COUPLER["directivity_db_min"]),
        "temp_drift_note": "Schottky Is doubles ~every 10 C; require temperature compensation or periodic calibration",
        "spice_deck": str(spice),
        "ngspice_status": "NOT RUN — ngspice not installed (no root). Deck ready.",
        "vdd_source": ADS1118["source_vdd"],
        "absmax_source": ADS1118["source_abs"],
    }

    # Propose clamp if any voltage near abs max
    max_v = max(r["V_fwd"] for r in header_rows)
    fix = None
    if max_v > ADS1118["vdd_v"]:
        fix = {
            "issue": f"Detector DC {max_v:.2f} V exceeds VDD={ADS1118['vdd_v']} V",
            "proposal": "Add series 4.7k + Schottky clamp to VDD and 10k divider, or lower R10/R11",
        }
    thr["absmax_fix"] = fix

    # C header style
    lines = [
        "/* Auto-generated expected ADS1118 codes — calibrate on hardware */",
        "#pragma once",
        "#include <stdint.h>",
        "typedef struct { int16_t fwd; int16_t rev; } swr_codes_t;",
        "typedef enum { SWR_NORMAL=0, SWR_WARN, SWR_HALT, SWR_OPEN, SWR_SHORT } swr_case_t;",
        "/* [band 0=VHF,1=UHF][case] at 5W nominal */",
        "static const swr_codes_t kSwrExpect_5W[2][5] = {",
    ]
    for bi, band in enumerate(("VHF", "UHF")):
        lines.append("  {")
        for name in ("Normal", "Warning", "Halt", "Open", "Short"):
            r = table[band]["5W"][name]
            lines.append(f"    {{ {r['pga_fwd']['code']}, {r['pga_rev']['code']} }}, /* {name} */")
        lines.append("  }," if bi == 0 else "  }")
    lines.append("};")
    (RESULTS / "swr_thresholds.h").write_text("\n".join(lines) + "\n")

    dump_json(RESULTS / "detectors.json", {"table": table, "thresholds": thr, "header_rows": header_rows})
    print("max Vfwd", max_v, "spice", spice)


if __name__ == "__main__":
    main()
