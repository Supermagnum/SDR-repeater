#!/usr/bin/env python3
"""RF voltage/current stress per filter/match component across VSWR load cases.

Method (schematic-level, documented assumption):
  Treat the antenna port J1 as the reference. For a given |Gamma| and phase,
  the forward wave at J1 is set so that delivered forward power is P_fwd
  (5 W or 6 W). Standing-wave voltage/current maxima on a lossless 50 Ohm
  line are Vmax = Vfwd*(1+|Gamma|), Imax = Ifwd*(1+|Gamma|).

  For each series L / shunt C we apply a first-order local stress estimate:
    - shunt C: V_c ~= Vmax at that node (conservative: use chain Vmax)
    - series L: I_l ~= Imax
  Dissipation from Q/ESR at the analysis frequency.

  This is intentionally conservative and does NOT replace a harmonic-balance
  or EM co-simulation after layout. Marked as schematic estimate.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from common import (
    LOAD_CASES,
    PART_RF,
    PA_OUT,
    PE42820,
    PE4312,
    COUPLER,
    P_TX_W,
    RESULTS,
    VHF_FILTER,
    dump_json,
    ensure_dirs,
    i_rms_matched,
    v_pk_matched,
)


def gamma_phases(case: dict) -> list[float]:
    if case["phases_deg"] is not None:
        return list(case["phases_deg"])
    return list(np.arange(0.0, 360.0, 10.0))


def stress_for_power(p_w: float, gamma_mag: float, f_hz: float) -> dict[str, Any]:
    vfwd_pk = v_pk_matched(p_w)
    ifwd_rms = i_rms_matched(p_w)
    # maxima on |Gamma| (phase-independent envelope)
    vmax = vfwd_pk * (1.0 + gamma_mag)
    imax = ifwd_rms * (1.0 + gamma_mag)
    # Also voltage across a series element spanning standing-wave nodes can
    # approach ~2*Vfwd*|Gamma| differential in worst phase — use vmax for shunt,
    # and for series L use imax; for series C use vmax.
    rows = []
    parts = {**{k: VHF_FILTER[k] for k in VHF_FILTER}, **{k: PA_OUT[k] for k in ("L3", "L4", "C6", "C7", "C10", "C12", "C13", "C14")}}
    for name, val in parts.items():
        meta = PART_RF.get(name, {})
        kind = "L" if name.startswith("L") else "C"
        if kind == "C":
            # I_c_rms = V_rms * w C; V_rms = vmax/sqrt(2)
            v_pk = vmax
            v_rms = v_pk / math.sqrt(2)
            i_rms = v_rms * (2 * math.pi * f_hz) * val
            Q = meta.get("Q", 1000)
            esr = 1.0 / (2 * math.pi * f_hz * val * Q) if Q and val else 0.0
            p_diss = i_rms**2 * esr
            rating_v = meta.get("Vdc", 50)
            # Murata RF voltage derating: often ~0.5..0.7 of DC at UHF for small C0G — assume 0.7
            rating_v_rf = rating_v * 0.7
            margin = 100.0 * (rating_v_rf - v_pk) / rating_v_rf if rating_v_rf else 0.0
            status = "PASS" if margin >= 30 else ("MARGINAL" if margin >= 0 else "FAIL")
            rows.append(
                {
                    "ref": name,
                    "type": "C",
                    "f_hz": f_hz,
                    "Vpk": v_pk,
                    "Irms": i_rms,
                    "Pdiss_W": p_diss,
                    "rating": f"Vdc={rating_v}V, Vrf_derated={rating_v_rf:.1f}V (0.7x assumption)",
                    "margin_pct": margin,
                    "status": status,
                    "src_rating": meta.get("src", "assumption"),
                }
            )
        else:
            i_rms = imax
            Q = meta.get("Q", 40)
            xl = 2 * math.pi * f_hz * val
            esr = xl / Q if Q else 0.0
            p_diss = i_rms**2 * esr
            v_pk = i_rms * xl * math.sqrt(2)
            irms_rat = meta.get("Irms", 0.5)
            isat = meta.get("Isat", irms_rat)
            margin_i = 100.0 * (irms_rat - i_rms) / irms_rat if irms_rat else 0.0
            status = "PASS" if margin_i >= 30 else ("MARGINAL" if margin_i >= 0 else "FAIL")
            # also flag Isat
            if i_rms > isat:
                status = "FAIL"
            rows.append(
                {
                    "ref": name,
                    "type": "L",
                    "f_hz": f_hz,
                    "Vpk": v_pk,
                    "Irms": i_rms,
                    "Pdiss_W": p_diss,
                    "rating": f"Irms={irms_rat}A Isat={isat}A",
                    "margin_pct": margin_i,
                    "status": status,
                    "src_rating": meta.get("src", "assumption"),
                }
            )
    return {"Vmax_pk": vmax, "Imax_rms": imax, "parts": rows}


def worst_over_phases(p_w: float, case_name: str, f_hz: float) -> dict:
    case = LOAD_CASES[case_name]
    g = case["gamma_mag"]
    # Envelope depends only on |Gamma| for this conservative model; still
    # record phase sweep count for report compliance.
    phases = gamma_phases(case)
    base = stress_for_power(p_w, g, f_hz)
    base["case"] = case_name
    base["p_w"] = p_w
    base["gamma_mag"] = g
    base["phases_swept"] = phases
    base["note"] = (
        "Conservative |Gamma| envelope; phase sweep recorded but Vmax/Imax "
        "use (1+|Gamma|) which bounds the standing-wave peaks."
    )
    return base


def switch_and_isolation_checks() -> dict:
    # Power at switch: ~5 W = 37 dBm. PE42820 abs max 45.5 dBm.
    p_dbm = 10 * math.log10(5) + 30
    margin_sw = PE42820["pmax_abs_dbm"] - p_dbm
    # Open/short: reflected power can present high voltage; still within CW rating if P<=45.5 dBm
    # Hot switching: typ +30 dBm — TX must be off before TR_SW (FAIL if hot-switched at 37 dBm)
    # TX leakage to RX: two switches? U3 routes PA to RFC or RX. Isolation RFC-RFx min 34 dB.
    leak_dbm = p_dbm - PE42820["isolation_rfc_rfx_db_min"]
    # Through U6/U7 default 2*31.5 = 63 dB atten + ~2*1.3 IL
    att_default = 2 * PE4312["default_att_db"] + 2 * PE4312["il_db_typ_1mhz_1ghz"]
    at_rfic_default = leak_dbm - att_default
    at_rfic_0db = leak_dbm - 2 * PE4312["il_db_typ_1mhz_1ghz"]
    return {
        "PA_fwd_dbm_5W": p_dbm,
        "PE42820_pmax_abs_dbm": PE42820["pmax_abs_dbm"],
        "PE42820_margin_db_vs_5W": margin_sw,
        "PE42820_status_5W": "PASS" if margin_sw >= 3 else "MARGINAL",
        "hot_switch_typ_dbm": PE42820["hot_switch_dbm_typ"],
        "hot_switch_at_5W": "FAIL — must blank TX before TR_SW (37 dBm > 30 dBm typ hot-switch)",
        "U2_pmax_w": COUPLER["pmax_w"],
        "U2_open_short_5W": "PASS — 5 W reflected within 10 W rating (datasheet Input Power max 10 W)",
        "leakage_to_RF_IN_dbm": leak_dbm,
        "PE4312_pmax_dbm": PE4312["pmax_abs_dbm"],
        "at_U6_input_vs_PMAX": leak_dbm - PE4312["pmax_abs_dbm"],
        "U6_status": "PASS" if leak_dbm <= PE4312["pmax_abs_dbm"] else "FAIL",
        "power_at_RFIC_default_att_dbm": at_rfic_default,
        "power_at_RFIC_0dB_att_dbm": at_rfic_0db,
        "RFIC_note": "Heimdall X1 / SX1255-class: treat >+10 dBm as damage risk (assumption — confirm RFIC abs max)",
        "RFIC_0dB_status": "FAIL" if at_rfic_0db > 10 else "PASS",
        "sources": [PE42820["source"], PE4312["source"], COUPLER["source"]],
    }


def main() -> None:
    ensure_dirs()
    out = {"vhf_150MHz": {}, "uhf_440MHz": {}, "switches": switch_and_isolation_checks()}
    for band, f in (("vhf_150MHz", 150e6), ("uhf_440MHz", 440e6)):
        for p in P_TX_W:
            key = f"{p:.0f}W"
            out[band][key] = {}
            for case in LOAD_CASES:
                out[band][key][case] = worst_over_phases(p, case, f)
    # Flatten worst status counts
    fails = []
    for band in ("vhf_150MHz", "uhf_440MHz"):
        for pkey, cases in out[band].items():
            for cname, data in cases.items():
                for row in data["parts"]:
                    if row["status"] != "PASS":
                        fails.append({"band": band, "power": pkey, "case": cname, **row})
    out["non_pass_highlights"] = sorted(fails, key=lambda r: r["margin_pct"])[:40]
    dump_json(RESULTS / "stress.json", out)
    print("stress rows non-PASS:", len(fails))
    print("switch checks:", out["switches"]["hot_switch_at_5W"])


if __name__ == "__main__":
    main()
