"""Shared constants and helpers for SDR-repeater RF analysis.

Topology and values are taken from the exported KiCad netlist
(PCB/analysis/sdr-repeater.net) unless explicitly noted as an assumption.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
RESULTS = ROOT / "results"
MODELS = ROOT / "models"
PLOTS = REPO / "docs" / "img"
NETLIST = ROOT / "sdr-repeater.net"
COMPONENTS_JSON = RESULTS / "components.json"

Z0 = 50.0
FREQ_VHF = (130e6, 175e6)
FREQ_UHF = (400e6, 480e6)
P_TX_W = (5.0, 6.0)  # service + GRF5604 margin

# Load cases at J1 (prompt table)
LOAD_CASES = {
    "Normal": {"vswr": 1.2, "gamma_mag": 0.091, "phases_deg": None},
    "Warning": {"vswr": 2.0, "gamma_mag": 0.333, "phases_deg": None},
    "Halt": {"vswr": 3.0, "gamma_mag": 0.5, "phases_deg": None},
    "Open": {"vswr": math.inf, "gamma_mag": 1.0, "phases_deg": [0.0]},
    "Short": {"vswr": math.inf, "gamma_mag": 1.0, "phases_deg": [180.0]},
}

# ETSI EN 300 113 / ITU-R SM.329 class-B-ish spurious for land-mobile ~5 W:
# use -36 dBm absolute below 1 GHz as the spur floor check used in this report
# (stated assumption; confirm against the exact licence class before CE marking).
SPUR_LIMIT_DBM = -36.0
SPUR_LIMIT_DBC_AT_5W = SPUR_LIMIT_DBM - (10 * math.log10(5) + 30)  # dBc vs 37 dBm

# VHF filter topology from netlist (swrfilters sheet):
# VHF -- C15sh -- (L5||C16) -- C17sh -- (L6||C18) -- C19sh -- (L7||C20) -- C21sh -- OUT
VHF_FILTER = {
    "C15": 33e-12,   # shunt in
    "L5": 36e-9,
    "C16": 2.7e-12,  # parallel with L5
    "C17": 75e-12,   # shunt
    "L6": 22e-9,
    "C18": 12e-12,   # parallel with L6
    "C19": 68e-12,   # shunt
    "L7": 24.5e-9,
    "C20": 15e-12,   # parallel with L7
    "C21": 27e-12,   # shunt out
}

# PA output matching (RF-power) — values from schematic Value fields / netlist
PA_OUT = {
    "L3": 23e-9,   # XR0908SQ-23N supply choke / match
    "L4": 2.4e-9,  # LQW18AN2N4
    "C6": 33e-12,
    "C7": 6.8e-12,
    "C10": 27e-12,
    "C12": 3e-12,
    "C13": 100e-12,  # DC block to RF2
    "C14": 100e-12,  # DC block to RF1
}

# Detector front-end (swr-volts netlist)
DETECTOR = {
    "R_series": 33.0,   # R6/R7
    "R_shunt": 18.0,    # R8/R9
    "R_load": 10e3,     # R10/R11
    "C_in": 10e-9,      # C22/C23
    "C_out": 10e-9,     # C24/C25
}

# Coupler RDC-20-52-10W+ datasheet REV.A (docs/RDC-20-52-10W+.pdf)
COUPLER = {
    "coupling_db": 19.0,
    "directivity_db_typ": 20.0,
    "directivity_db_min": 14.0,
    "mainline_loss_db": 0.3,
    "pmax_w": 10.0,
    "source": "Mini-Circuits RDC-20-52-10W+ datasheet REV.A ECO-021586, 240430",
}

# PE42820 datasheet (docs/pe42820ds.pdf)
PE42820 = {
    "il_db_typ": 0.30,
    "isolation_rfc_rfx_db_min": 34.0,
    "isolation_rfx_rfx_db_min": 34.0,
    "pmax_abs_dbm": 45.5,
    "hot_switch_dbm_typ": 30.0,
    "source": "pSemi PE42820 datasheet (docs/pe42820ds.pdf)",
}

# PE4312
PE4312 = {
    "il_db_typ_1mhz_1ghz": 1.3,
    "il_db_max_1mhz_1ghz": 1.5,
    "pmax_abs_dbm": 30.0,
    "default_att_db": 31.5,
    "source": "pSemi PE4312 datasheet Table 1/electrical (docs/pe4312ds.pdf)",
}

# ADS1118
ADS1118 = {
    "vdd_v": 3.3,  # netlist: U5.8 on +3V3
    "ain_abs_max": (-0.3, 3.3 + 0.3),
    "fsr_options_v": [0.256, 0.512, 1.024, 2.048, 4.096, 6.144],
    "source_vdd": "netlist: U5 pin 8 on +3V3",
    "source_abs": "TI ADS1118 datasheet Absolute Maximum Ratings (docs/ads1118.pdf)",
}

# LFCN-490+ typical IL from Mini-Circuits datasheet REV.N / performance table
LFCN490_TABLE = [
    # f_MHz, IL_dB_25C, RL_in_approx from VIEW pdf (+25C IL column)
    (1, 0.05),
    (100, 0.25),
    (490, 0.82),
    (650, 2.45),
    (780, 26.27),
    (790, 30.75),
    (810, 41.27),
    (880, 48.37),
    (1050, 39.38),
    (1485, 67.14),
    (2065, 66.75),
    (2500, 54.57),
]

# Component ESR/Q assumptions where vendor S-params unavailable (flagged)
# Q/ESR sources noted per family
PART_RF = {
    "C15": {"C": 33e-12, "tol": 0.05, "Vdc": 50, "Q": 1000, "family": "C0G 0603 assumed", "src": "assumption: C0G Q~1000 @VHF"},
    "C16": {"C": 2.7e-12, "tol": 0.05, "Vdc": 50, "Q": 1000, "family": "C0G 0603 assumed", "src": "assumption"},
    "C17": {"C": 75e-12, "tol": 0.05, "Vdc": 50, "Q": 800, "family": "C0G 0603 assumed", "src": "assumption"},
    "C18": {"C": 12e-12, "tol": 0.05, "Vdc": 50, "Q": 1000, "family": "C0G", "src": "assumption"},
    "C19": {"C": 68e-12, "tol": 0.05, "Vdc": 50, "Q": 800, "family": "C0G 0603 assumed", "src": "assumption"},
    "C20": {"C": 15e-12, "tol": 0.05, "Vdc": 50, "Q": 1000, "family": "C0G 0603 assumed", "src": "assumption"},
    "C21": {"C": 27e-12, "tol": 0.05, "Vdc": 50, "Q": 1000, "family": "C0G 0603 assumed", "src": "assumption"},
    "L5": {"L": 36e-9, "tol": 0.05, "Irms": 0.7, "Isat": 1.0, "Q": 40, "srf_mhz": 1500, "src": "assumption: 0603 wirewound Q~40"},
    "L6": {"L": 22e-9, "tol": 0.05, "Irms": 0.8, "Isat": 1.2, "Q": 45, "srf_mhz": 1800, "src": "assumption"},
    "L7": {"L": 24.5e-9, "tol": 0.05, "Irms": 0.8, "Isat": 1.2, "Q": 45, "srf_mhz": 1700, "src": "assumption: MPN missing"},
    "L3": {"L": 23e-9, "tol": 0.05, "Irms": 3.0, "Isat": 4.0, "Q": 100, "srf_mhz": 2000, "src": "Coilcraft 0908SQ family typical (assumption pending exact DS page)"},
    "L4": {"L": 2.4e-9, "tol": 0.05, "Irms": 1.0, "Isat": 1.5, "Q": 60, "srf_mhz": 6000, "src": "Murata LQW18AN typical assumption"},
    "C6": {"C": 33e-12, "tol": 0.01, "Vdc": 50, "Q": 1000, "src": "GJM1555 C0G typical"},
    "C7": {"C": 6.8e-12, "tol": 0.05, "Vdc": 50, "Q": 1000, "src": "GJM1555"},
    "C10": {"C": 27e-12, "tol": 0.05, "Vdc": 50, "Q": 1000, "src": "assumption"},
    "C12": {"C": 3e-12, "tol": 0.05, "Vdc": 50, "Q": 1000, "src": "GJM1555"},
    "C13": {"C": 100e-12, "tol": 0.05, "Vdc": 50, "Q": 1000, "src": "GRM1555 C0G"},
    "C14": {"C": 100e-12, "tol": 0.05, "Vdc": 50, "Q": 1000, "src": "GRM1555 C0G"},
}


def v_pk_matched(p_w: float, z0: float = Z0) -> float:
    """Peak voltage into matched Z0: Vpk = sqrt(2*P*Z0)."""
    return math.sqrt(2.0 * p_w * z0)


def i_rms_matched(p_w: float, z0: float = Z0) -> float:
    return math.sqrt(p_w / z0)


def ensure_dirs() -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    MODELS.mkdir(parents=True, exist_ok=True)
    PLOTS.mkdir(parents=True, exist_ok=True)


def dump_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, default=str))
