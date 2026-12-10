#!/usr/bin/env python3
"""Rev2 isolation — architecture: U3=T/R, U4=band. Per-board one band TX or RX."""
from __future__ import annotations

import math

from common import PE42820, PE4312, RESULTS, dump_json, ensure_dirs


def main() -> None:
    ensure_dirs()
    p_tx_dbm = 10 * math.log10(5) + 30  # 37 dBm
    iso_u3 = PE42820["isolation_rfc_rfx_db_min"]  # off-port RFC–RFx when other RFx active
    # During TX: RFC↔RF1 (TX) ON; RF2 (RX) is off-port → leakage RFC→RF2 ≈ ISO
    # Path: PA -- match -- RF1; RF2 -- C13 -- RF_IN -- U6 -- U7 -- RFIC
    leak_rf_in = p_tx_dbm - iso_u3
    target = 50.0
    shortfall = target - iso_u3
    at_u6 = leak_rf_in
    at_rfic_default = leak_rf_in - (2 * PE4312["default_att_db"] + 2 * PE4312["il_db_typ_1mhz_1ghz"])
    at_rfic_0db = leak_rf_in - 2 * PE4312["il_db_typ_1mhz_1ghz"]

    u4_iso = PE42820["isolation_rfx_rfx_db_min"]
    # VHF 3rd harmonic into idle UHF path through U4 off port
    vhf_h3_note = (
        "With U4 selecting VHF, UHF port isolation ≥34 dB (datasheet RFx–RFx min). "
        "VHF 3rd harmonic (390–525 MHz) still reaches the idle UHF filter input attenuated by U4 ISO."
    )

    out = {
        "architecture": "U3=T/R (RF1 TX / RF2 RX ↔ RFC); U4=VHF/UHF band; one band TX or RX at a time",
        "U3_off_port_isolation_db": iso_u3,
        "source": PE42820["source"],
        "TX_to_RF_IN_dbm_at_5W": leak_rf_in,
        "target_isolation_db": target,
        "verdict_TX_RX_on_board": "BELOW TARGET",
        "shortfall_db": shortfall,
        "consequence": (
            f"On-board TX→RX isolation is {iso_u3} dB vs {target} dB target "
            f"(shortfall {shortfall:.1f} dB). Receiver protection relies on PE4312 "
            f"default attenuation and must not assume 50 dB switch isolation. "
            f"Leakage at RF_IN ≈ {leak_rf_in:.1f} dBm during 5 W TX."
        ),
        "power_at_PE4312_input_dbm": at_u6,
        "PE4312_abs_max_dbm": PE4312["pmax_abs_dbm"],
        "PE4312_vs_abs_max": "OK" if at_u6 <= PE4312["pmax_abs_dbm"] else "EXCEEDS",
        "power_at_RFIC_default_att_dbm": at_rfic_default,
        "power_at_RFIC_0dB_att_dbm": at_rfic_0db,
        "RFIC_abs_max": "TBD from Heimdall X1 chip design (do not assume +10 dBm)",
        "U4_VHF_UHF_isolation_db": u4_iso,
        "U4_note": vhf_h3_note,
        "board_to_board_layout": "PENDING LAYOUT (≥50 dB)",
        "vendor_sparams": "PE42820/PE4312 Touchstone not in docs/; numbers from datasheet tables",
        "rev1_change": "Rev1 marked TX→RX PASS on PE4312 abs max; rev2 separates BELOW TARGET vs abs-max OK",
    }
    dump_json(RESULTS / "isolation_v2.json", out)
    print(out["verdict_TX_RX_on_board"], out["consequence"])


if __name__ == "__main__":
    main()
