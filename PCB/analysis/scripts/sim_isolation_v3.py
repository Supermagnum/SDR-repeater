#!/usr/bin/env python3
"""Rev3 isolation using vendor PE42820 S3P from docs/pe42820_s-parameters.zip.

Port map (PE42820_Readme.txt): P1=RFC, P2=RF1, P3=RF2.
TX state = RF1 ON file: through RFC↔RF1; off-port leak to RF2 via S31 (RFC→RF2) / S32 (RF1→RF2).
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import skrf as rf

from common import MODELS, PE42820, PE4312, RESULTS, dump_json, ensure_dirs

RF1_ON = MODELS / "vendor" / "PE42820" / "S_pe42820_20130626_new_25C_3.400V_3.100V_0.000V_RF1__SN4_A.s3p"
RF2_ON = MODELS / "vendor" / "PE42820" / "S_pe42820_20130626_new_25C_3.400V_3.100V_0.000V_RF2__SN4_A.s3p"


def db(x: complex) -> float:
    return 20 * math.log10(abs(x) + 1e-30)


def iso_at(n: rf.Network, f_hz: float) -> dict:
    idx = int(np.argmin(np.abs(n.f - f_hz)))
    s = n.s[idx]
    # RF1 ON: through S21; off-port RFC→RF2 = S31; RF1→RF2 = S32
    return {
        "f_Hz": float(n.f[idx]),
        "IL_RFC_RF1_dB": -db(s[1, 0]),
        "ISO_RFC_RF2_dB": -db(s[2, 0]),
        "ISO_RF1_RF2_dB": -db(s[2, 1]),
        "ISO_off_port_worst_dB": min(-db(s[2, 0]), -db(s[2, 1])),
    }


def main() -> None:
    ensure_dirs()
    n_tx = rf.Network(str(RF1_ON))  # TX: RF1 connected to RFC
    n_rx = rf.Network(str(RF2_ON))

    bands = {
        "VHF_150MHz": iso_at(n_tx, 150e6),
        "UHF_440MHz": iso_at(n_tx, 440e6),
    }
    # Also sample across bands
    sweep = []
    for f_mhz in list(range(130, 176, 5)) + list(range(400, 481, 10)):
        r = iso_at(n_tx, f_mhz * 1e6)
        r["f_MHz"] = f_mhz
        sweep.append(r)

    p_tx_dbm = 10 * math.log10(5) + 30
    target = 50.0
    ds_min = PE42820["isolation_rfc_rfx_db_min"]

    per_band = {}
    for name, r in bands.items():
        iso = r["ISO_off_port_worst_dB"]
        leak = p_tx_dbm - iso
        shortfall = target - iso
        verdict = "BELOW TARGET" if iso < target else "MEETS TARGET (this S3P unit/condition)"
        per_band[name] = {
            **r,
            "TX_to_RF_IN_dbm_at_5W": leak,
            "verdict_vs_50dB": verdict,
            "shortfall_vs_50dB": shortfall if iso < target else 0.0,
            "vs_datasheet_min_34dB": "above DS min" if iso >= ds_min else "below DS min",
            "power_at_PE4312_dbm": leak,
            "PE4312_abs_max_ok": leak <= PE4312["pmax_abs_dbm"],
            "power_at_RFIC_default_att_dbm": leak
            - (2 * PE4312["default_att_db"] + 2 * PE4312["il_db_typ_1mhz_1ghz"]),
            "power_at_RFIC_0dB_att_dbm": leak - 2 * PE4312["il_db_typ_1mhz_1ghz"],
        }

    # U4 band switch: same part; RFx–RFx from RF1-ON file S32
    u4 = {
        "VHF_150MHz_RFx_RFx_dB": bands["VHF_150MHz"]["ISO_RF1_RF2_dB"],
        "UHF_440MHz_RFx_RFx_dB": bands["UHF_440MHz"]["ISO_RF1_RF2_dB"],
        "note": "U4 uses same PE42820; VHF↔UHF isolation ≈ RFx–RFx from vendor S3P",
    }

    out = {
        "architecture": "U3=T/R (RF1 TX / RF2 RX ↔ RFC); U4=VHF/UHF band",
        "vendor_files": {
            "zip": "docs/pe42820_s-parameters.zip",
            "RF1_ON": str(RF1_ON),
            "RF2_ON": str(RF2_ON),
            "conditions": "25C, VDD=3.4V, VIH=3.1V, SN4, de-embedded (PE42820_Readme.txt)",
            "ports": "P1=RFC, P2=RF1, P3=RF2",
        },
        "datasheet_ISO_min_dB": ds_min,
        "datasheet_source": PE42820["source"],
        "per_band_TX_RF1_ON": per_band,
        "sweep_ISO_off_port_dB": [
            {"f_MHz": s["f_MHz"], "ISO_off_port_worst_dB": s["ISO_off_port_worst_dB"], "IL_dB": s["IL_RFC_RF1_dB"]}
            for s in sweep
        ],
        "U4": u4,
        "RFIC_abs_max": "TBD from Heimdall X1 chip design",
        "board_to_board_layout": "PENDING LAYOUT (≥50 dB)",
        "PE4312_touchstone": "Still absent — only pe4312ds.pdf in docs/",
        "consequence": (
            "Vendor S3P (one unit, 25 °C): VHF off-port ISO ≈52 dB meets 50 dB target on this file; "
            "UHF ≈42.5 dB remains BELOW TARGET by ~7.5 dB. Datasheet guaranteed min remains 34 dB — "
            "do not treat S3P as production floor. PE4312 default att still required for RX protection margin."
        ),
        "rev3_change": "Replaces datasheet-only 34 dB with measured S3P; UHF still BELOW TARGET; VHF meets on this file",
    }
    dump_json(RESULTS / "isolation_v3.json", out)
    for k, v in per_band.items():
        print(k, f"ISO={v['ISO_off_port_worst_dB']:.2f} dB", v["verdict_vs_50dB"], f"leak={v['TX_to_RF_IN_dbm_at_5W']:.2f} dBm")
    print(out["consequence"])


if __name__ == "__main__":
    main()
