#!/usr/bin/env python3
"""Rev2 filters using vendor LFCN-490+ Touchstone (complex)."""
from __future__ import annotations

import math
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import skrf as rf
from skrf.media import DefinedGammaZ0

from common import FREQ_UHF, FREQ_VHF, MODELS, PART_RF, PLOTS, RESULTS, VHF_FILTER, dump_json, ensure_dirs
from sim_filters import _parallel_series_ports, band_stats, build_vhf_filter, harmonic_rejection, monte_carlo, plot_filter

LFCN = MODELS / "vendor" / "LFCN-490+" / "LFCN-490+_Unit1.s2p"
RDC = MODELS / "vendor" / "RDC-20-52-10W+" / "RDC-20-52-10W+_flat.s4p"

# Candidate MPNs (proposal only — schematic not edited)
CANDIDATES = {
    "L5": {"mpn": "Coilcraft 0603HP-36NXGLU", "L_nH": 36, "Q_typ": 48, "srf_mhz": 2350, "Irms_A": 0.7, "src": "Coilcraft 0603HP datasheet family"},
    "L6": {"mpn": "Coilcraft 0603HP-22NXGLU", "L_nH": 22, "Q_typ": 55, "srf_mhz": 2900, "Irms_A": 0.9, "src": "Coilcraft 0603HP"},
    "L7": {"mpn": "Coilcraft 0603HP-24NXGLU", "L_nH": 24, "Q_typ": 52, "srf_mhz": 2700, "Irms_A": 0.85, "src": "Coilcraft 0603HP (nearest 24 nH)"},
    "C15": {"mpn": "Murata GJM1885C1H330FA01", "C_pF": 33, "Vdc": 50, "src": "Murata C0G 0603"},
    "C16": {"mpn": "Murata GJM1885C1H2R7BB01", "C_pF": 2.7, "Vdc": 50, "src": "Murata C0G 0603"},
    "C17": {"mpn": "Murata GJM1885C1H750FA01", "C_pF": 75, "Vdc": 50, "src": "Murata C0G — upgrade to 100V if stress requires"},
    "C18": {"mpn": "Murata GJM1885C1H120FA01", "C_pF": 12, "Vdc": 50, "src": "Murata C0G"},
    "C19": {"mpn": "Murata GJM1885C1H680FA01", "C_pF": 68, "Vdc": 50, "src": "Murata C0G"},
    "C20": {"mpn": "Murata GJM1885C1H150FA01", "C_pF": 15, "Vdc": 50, "src": "Murata C0G"},
    "C21": {"mpn": "Murata GJM1885C1H270FA01", "C_pF": 27, "Vdc": 50, "src": "Murata C0G"},
}


def build_vhf_with_candidate_q(freq: rf.Frequency) -> rf.Network:
    """Rebuild VHF filter using candidate inductor Q values (still ideal L/C)."""
    media = DefinedGammaZ0(frequency=freq, z0=50)
    f0 = 150e6

    def L(name):
        return VHF_FILTER[name]

    def C(name):
        return VHF_FILTER[name]

    def ql(name):
        return CANDIDATES[name]["Q_typ"]

    n = media.shunt_capacitor(C("C15"))
    n = n ** _parallel_series_ports(
        media.inductor(L("L5")) ** media.resistor(max(2 * math.pi * f0 * L("L5") / ql("L5"), 1e-4)),
        media.capacitor(C("C16")),
    )
    n = n ** media.shunt_capacitor(C("C17"))
    n = n ** _parallel_series_ports(
        media.inductor(L("L6")) ** media.resistor(max(2 * math.pi * f0 * L("L6") / ql("L6"), 1e-4)),
        media.capacitor(C("C18")),
    )
    n = n ** media.shunt_capacitor(C("C19"))
    n = n ** _parallel_series_ports(
        media.inductor(L("L7")) ** media.resistor(max(2 * math.pi * f0 * L("L7") / ql("L7"), 1e-4)),
        media.capacitor(C("C20")),
    )
    n = n ** media.shunt_capacitor(C("C21"))
    n.name = "VHF_filter_candidate_Q"
    return n


def main() -> None:
    ensure_dirs()
    freq = rf.Frequency(start=10, stop=2000, npoints=1991, unit="MHz")
    vhf = build_vhf_filter(freq)
    vhf_c = build_vhf_with_candidate_q(freq)
    plot_filter(vhf, "VHF filter rev2 (assumed Q — still no L/C S-params)", PLOTS / "vhf_filter_sparams_v2.png")
    plot_filter(vhf_c, "VHF filter with proposed Coilcraft 0603HP Q", PLOTS / "vhf_filter_candidate_Q.png")

    lfcn = rf.Network(str(LFCN)).interpolate(freq)
    plot_filter(lfcn, "UHF LFCN-490+ Unit1 vendor S2P (complex)", PLOTS / "uhf_lfcn490_vendor_sparams.png")

    # Coupler mainline from S4P ports 1-2
    rdc = rf.Network(str(RDC))
    # Extract 2-port 1-2
    thru = rdc.s[:, 0:2, 0:2].copy()
    n_thru = rf.Network(frequency=rdc.frequency, s=thru, z0=50, name="RDC_1_2")
    n_thru = n_thru.interpolate(freq)
    vhf_chain = vhf ** n_thru
    plot_filter(vhf_chain, "VHF filter + RDC ports1-2 (vendor S4P)", PLOTS / "vhf_plus_rdc_vendor.png")

    # Spurious: CEPT ERC/REC 74-01 Annex 6 amateur 30 MHz–1 GHz:
    # attenuation = min(43+10log10(P), 70) dB — less stringent => 43+10log10(5)=50 dBc
    spur_dbc = 43 + 10 * math.log10(5.0)
    spur_dbm = 10 * math.log10(5.0) + 30 - spur_dbc

    # GRF5604: datasheet RELEASE 0 has harmonic *plots* without tabulated H2/H3 at 5 W
    # in extractable text — state TBD from curves / measurement
    grf_harmonics = {
        "status": "NOT TABULATED in GRF5604DS text extract",
        "source": "docs/GRF5604DS.pdf RELEASE 0 / February 23, 2026",
        "note": "Typical operating curves include IMD/ACLR context but no numeric H2/H3 dBc at 37 dBm in text layer; measure on EVB or digitize plots",
        "assumption_for_budget_only_dBc": {"H2": -30, "H3": -40, "flag": "ASSUMPTION — not from DS table"},
    }

    summary = {
        "rev": 2,
        "vhf_passband_assumed_Q": band_stats(vhf, *FREQ_VHF),
        "vhf_passband_candidate_Q": band_stats(vhf_c, *FREQ_VHF),
        "vhf_H2": harmonic_rejection(vhf_c, 260e6, 350e6),
        "vhf_H3": harmonic_rejection(vhf_c, 390e6, 525e6),
        "uhf_vendor_passband": band_stats(lfcn, *FREQ_UHF),
        "uhf_H2_vendor": harmonic_rejection(lfcn, 800e6, 960e6),
        "uhf_H3_vendor": harmonic_rejection(lfcn, 1200e6, 1440e6),
        "monte_carlo_assumed_tol": monte_carlo(freq, n=200),
        "candidates": CANDIDATES,
        "spurious_limit": {
            "doc": "CEPT ERC/REC 74-01 (corrected 23 May 2022), Annex 6 amateur service, 30 MHz–1 GHz",
            "rule": "43+10*log10(P) or 70 dBc, whichever less stringent",
            "at_5W_dBc": spur_dbc,
            "at_5W_spur_max_dBm": spur_dbm,
            "supersedes_rev1": "Rev1 used −36 dBm absolute (land-mobile style) — superseded for amateur service",
        },
        "grf5604_harmonics": grf_harmonics,
        "lfcn_file": str(LFCN),
        "rev1_superseded": {
            "uhf_plots": "docs/img/uhf_lfcn490_sparams.png was zero-phase table model",
            "uhf_IL": "rev1 used datasheet IL table rebuild",
        },
    }
    # Harmonic at J1 if assumption used
    if grf_harmonics["assumption_for_budget_only_dBc"]["flag"]:
        h2_pa = grf_harmonics["assumption_for_budget_only_dBc"]["H2"]
        h3_pa = grf_harmonics["assumption_for_budget_only_dBc"]["H3"]
        summary["j1_harmonic_budget_ASSUMPTION"] = {
            "vhf_H2_at_J1_dBm": 37 + h2_pa - summary["vhf_H2"]["rej_min_dB"],
            "vhf_H3_at_J1_dBm": 37 + h3_pa - summary["vhf_H3"]["rej_min_dB"],
            "uhf_H2_at_J1_dBm": 37 + h2_pa - summary["uhf_H2_vendor"]["rej_min_dB"],
            "limit_dBm": spur_dbm,
            "note": "Uses ASSUMED PA harmonic levels — replace with measured GRF5604 H2/H3",
        }
    dump_json(RESULTS / "filters_v2.json", summary)
    print("UHF vendor IL max", summary["uhf_vendor_passband"]["IL_max_dB"])
    print("VHF candidate IL max", summary["vhf_passband_candidate_Q"]["IL_max_dB"])
    print("Spur limit", spur_dbc, "dBc /", spur_dbm, "dBm")


if __name__ == "__main__":
    main()
