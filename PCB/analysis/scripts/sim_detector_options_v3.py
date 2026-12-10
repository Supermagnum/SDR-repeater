#!/usr/bin/env python3
"""Rev3 detector design options (a)(b)(c) — proposal only.

(a) as-drawn R6/R8 tap
(b) diode across full 51 Ω
(c) AD8307 log detector (Analog Devices) — DC–500 MHz, Vs=2.7–5.5 V (3.3 V OK)
    Datasheet: AD8307, slope ≈ 25 mV/dB, intercept ≈ −84 dBm (typ), pin −75…+17 dBm useful
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from common import RESULTS, dump_json, ensure_dirs
from sim_detectors_v3 import choose_pga, coupler_meta, coupled_powers

# AD8307 transfer (datasheet typical): Vout = SLOPE * (Pin_dBm - INTERCEPT)
# AD8307 Rev.D: logarithmic slope 25 mV/dB, intercept −84 dBm (approx from Electrical Characteristics)
AD8307 = {
    "mpn": "AD8307ARZ",
    "vendor": "Analog Devices",
    "freq_mhz": (0.001, 500),
    "vs_v": (2.7, 5.5),
    "slope_v_per_db": 0.025,
    "intercept_dbm": -84.0,
    "pin_range_dbm": (-75, 17),
    "tempco_note": "Log conformance / intercept drift: see AD8307 Fig. intercept vs temp; ~±1–2 dB class over −40…+85 °C (datasheet plots)",
    "source": "Analog Devices AD8307 datasheet (cite; not in repo docs/ — required download if adopting)",
}


def ad8307_vout(pin_dbm: float) -> float:
    return AD8307["slope_v_per_db"] * (pin_dbm - AD8307["intercept_dbm"])


def temp_drift_diode_factor() -> dict:
    """BAT15 Is doubles ~every 10 °C → Vf / output shift estimate."""
    return {
        "mechanism": "Schottky Is ~2×/10 °C; peak DC shifts several tens of mV over −20…+60 °C",
        "estimate_mV_span": "±30–80 mV order (calibrate; ngspice temp sweep not run in rev3)",
        "range_C": (-20, 60),
    }


def main() -> None:
    ensure_dirs()
    det = json.loads((RESULTS / "detectors_v3.json").read_text()) if (RESULTS / "detectors_v3.json").exists() else None
    if det is None:
        print("detectors_v3.json missing — run sim_detectors_v3.py first; writing AD8307-only skeleton")
        curves_a = curves_b = None
    else:
        curves_a = det["curves_as_drawn"]
        curves_b = det["curves_full_term_option_b"]

    def v_of(curves, band, pdbm):
        xs = np.array([r["p_dbm"] for r in curves[band]])
        ys = np.array([r["v_dc"] for r in curves[band]])
        return float(np.interp(pdbm, xs, ys))

    phases = np.arange(0, 360, 10)
    options = {}

    for opt, curves, name in (
        ("a_as_drawn", curves_a, "as-drawn R6/R8 tap"),
        ("b_full_51ohm", curves_b, "diode across 51 Ω"),
    ):
        if curves is None:
            options[opt] = {"status": "pending_detectors_v3"}
            continue
        rows = {}
        for band, f in (("VHF", 150e6), ("UHF", 440e6)):
            rows[band] = {}
            for cname, gmag in (("Normal", 0.091), ("Warning", 0.333), ("Halt", 0.5)):
                meta = coupler_meta(5.0, gmag + 0j, f)
                pr = coupled_powers(meta, "rev", phases)
                vr = [v_of(curves, band, 10 * math.log10(max(x, 1e-18)) + 30) for x in pr]
                rows[band][cname] = {
                    "P_rev_dBm_min": float(10 * np.log10(pr.min()) + 30),
                    "P_rev_dBm_max": float(10 * np.log10(pr.max()) + 30),
                    "V_rev_min": float(min(vr)),
                    "V_rev_max": float(max(vr)),
                }
        # dynamic range from transfer
        vmin = min(r["v_dc"] for b in curves.values() for r in b)
        vmax = max(r["v_dc"] for b in curves.values() for r in b)
        # 6W open abs max
        worst = 0.0
        for band, f in (("VHF", 150e6), ("UHF", 440e6)):
            meta = coupler_meta(6.0, 1 + 0j, f)
            for port in ("fwd", "rev"):
                pw = coupled_powers(meta, port, phases)
                for x in pw:
                    worst = max(worst, v_of(curves, band, 10 * math.log10(max(x, 1e-18)) + 30))
        options[opt] = {
            "name": name,
            "reverse_at_5W": rows,
            "dynamic_range_V": {"v_min": vmin, "v_max": vmax, "from_transfer_dBm": "see curves"},
            "temperature": temp_drift_diode_factor(),
            "ads1118": choose_pga(worst),
            "abs_max_at_6W_open_V": worst,
            "abs_max_margin_V": 3.6 - worst,
        }

    # Option (c) AD8307 — datasheet equation on coupled power
    rows_c = {}
    for band, f in (("VHF", 150e6), ("UHF", 440e6)):
        rows_c[band] = {}
        for cname, gmag in (("Normal", 0.091), ("Warning", 0.333), ("Halt", 0.5)):
            meta = coupler_meta(5.0, gmag + 0j, f)
            pr = coupled_powers(meta, "rev", phases)
            pdbm = 10 * np.log10(pr) + 30
            vo = [ad8307_vout(float(p)) for p in pdbm]
            rows_c[band][cname] = {
                "P_rev_dBm_min": float(pdbm.min()),
                "P_rev_dBm_max": float(pdbm.max()),
                "V_rev_min": float(min(vo)),
                "V_rev_max": float(max(vo)),
            }
    # coupled fwd ~18 dBm at 5W; at 6W open both ports ~19 dBm
    v_at_18 = ad8307_vout(18)
    v_at_22 = ad8307_vout(22)
    v_at_m10 = ad8307_vout(-10)
    # clamp to useful range note: AD8307 max input +17 dBm — 18–19 dBm is at/above abs max → need atten
    options["c_AD8307"] = {
        "name": "AD8307 log detector on 3.3 V",
        "part": AD8307,
        "reverse_at_5W": rows_c,
        "dynamic_range_V": {"v_at_-10dBm": v_at_m10, "v_at_18dBm": v_at_18, "span_V": v_at_18 - v_at_m10},
        "temperature": {
            "range_C": (-20, 60),
            "note": AD8307["tempco_note"],
            "advantage": "Log intercept/slope much more stable than bare Schottky for SWR ratios",
        },
        "ads1118": choose_pga(max(v_at_22, 2.5)),
        "abs_max_at_6W_open_V": v_at_22,
        "abs_max_margin_V": 3.6 - v_at_22,
        "critical": "AD8307 absolute max RF input ≈ +17 to +20 dBm class — coupled 18 dBm needs ≥3–6 dB pad before IC",
        "required_pad_db": 6,
        "vout_with_6dB_pad_at_18dBm_coupled": ad8307_vout(18 - 6),
    }

    # Recommendation
    recommendation = {
        "choice": "c_AD8307_with_6dB_pad",
        "why": (
            "As-drawn tap compresses reverse codes at 1.2:1 into noise; full 51 Ω improves level but still square-law "
            "temperature drift. AD8307 on 3.3 V gives linear-in-dB SWR over 130–480 MHz with stable slope; add 6 dB "
            "pad so coupler port stays within IC input rating at 6 W open."
        ),
        "runner_up": "b_full_51ohm if staying discrete — roughly recovers the validation-scale volts",
    }

    dump_json(
        RESULTS / "detector_options_v3.json",
        {"options": options, "recommendation": recommendation},
    )
    print(json.dumps(recommendation, indent=2))


if __name__ == "__main__":
    main()
