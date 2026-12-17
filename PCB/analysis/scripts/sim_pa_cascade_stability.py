#!/usr/bin/env python3
"""PA cascade gain bookkeeping + VCC1 stability (mu) for UHF and VHF.

Fixes prior false attributions:
- match_body_* "loss" must NOT be bare 3-port S21(f) roll-off with VCC1=50 ohm
- Lfeed is a shunt VCC2 choke, not a series thru element (no passive gain)

VCC1 model (as-drawn bug): supply-side caps only => Zpin = jwL => mu_min ~ -0.201 @ 86 MHz.
Fix: pin-side 100 nF || 1 nF + optional RC damper 10 ohm + 1 uF.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import skrf as rf

ROOT = Path(__file__).resolve().parents[3]
RESULTS = Path(__file__).resolve().parents[1] / "results"
S3P = ROOT / "docs" / "GRF5604_S3P.zip"
S3P_DIR = Path("/tmp/grf5604_s3p/GRF5604_S3P")
if not (S3P_DIR / "GRF5604_DC2322_Vcc12_5p0v_246mA_Vbias5v_P1RFin_P2Vcc1_P3Vcc2_RFout.s3p").exists():
    import zipfile
    S3P_DIR.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ROOT / "docs" / "GRF5604_S3P.zip") as z:
        z.extractall(S3P_DIR.parent)

N3_PATH = S3P_DIR / "GRF5604_DC2322_Vcc12_5p0v_246mA_Vbias5v_P1RFin_P2Vcc1_P3Vcc2_RFout.s3p"


def mu_factor(n2: rf.Network) -> np.ndarray:
    s = n2.s
    s11, s12, s21, s22 = s[:, 0, 0], s[:, 0, 1], s[:, 1, 0], s[:, 1, 1]
    delta = s11 * s22 - s12 * s21
    return (1 - np.abs(s11) ** 2) / (np.abs(s22 - delta * np.conj(s11)) + np.abs(s12 * s21))


def term_vcc1(n3: rf.Network, Z: np.ndarray) -> rf.Network:
    g = (Z - 50) / (Z + 50)
    load = rf.Network(frequency=n3.frequency, s=g.reshape(-1, 1, 1), z0=50)
    return rf.network.connect(n3, 1, load, 0)


def abcd_cascade(w, sections):
    A = np.ones_like(w, dtype=complex)
    B = np.zeros_like(w, dtype=complex)
    C = np.zeros_like(w, dtype=complex)
    D = np.ones_like(w, dtype=complex)
    for typ, val in sections:
        if typ == "series":
            A, B, C, D = A, A * val + B, C, C * val + D
        else:
            A, B, C, D = A + B * val, B, C + D * val, D
    return A, B, C, D


def abcd_to_network(freq, A, B, C, D, Z0=50.0) -> rf.Network:
    den = A + B / Z0 + C * Z0 + D
    s = np.zeros((len(A), 2, 2), dtype=complex)
    s[:, 0, 0] = (A + B / Z0 - C * Z0 - D) / den
    s[:, 1, 0] = 2 / den
    s[:, 0, 1] = 2 * (A * D - B * C) / den
    s[:, 1, 1] = (-A + B / Z0 - C * Z0 + D) / den
    return rf.Network(frequency=freq, s=s, z0=50)


def s21_db(n: rf.Network, f_mhz: float) -> float:
    i = int(np.argmin(np.abs(n.f / 1e6 - f_mhz)))
    return float(20 * np.log10(np.abs(n.s[i, 1, 0]) + 1e-30))


def main() -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    n3 = rf.Network(str(N3_PATH))
    freq = n3.frequency
    w = 2 * np.pi * freq.f
    L_vcc1 = 20e-9

    # --- Stability ---
    Z_before = 1j * w * L_vcc1  # as-drawn: no pin C
    Cpin = 100e-9 + 1e-9
    Y_after = 1j * w * Cpin + 1 / (10 + 1 / (1j * w * 1e-6)) + 1 / (1j * w * L_vcc1)
    Z_after = 1 / Y_after

    def mu_stats(Z):
        mu = mu_factor(term_vcc1(n3, Z))
        j = int(np.nanargmin(mu))
        return {
            "mu_min": float(mu[j]),
            "mu_min_MHz": float(freq.f[j] / 1e6),
            "mu_86MHz": float(mu[np.argmin(np.abs(freq.f / 1e6 - 86))]),
            "mu_145MHz": float(mu[np.argmin(np.abs(freq.f / 1e6 - 145))]),
            "mu_435MHz": float(mu[np.argmin(np.abs(freq.f / 1e6 - 435))]),
        }

    stability = {
        "before_no_pin_bypass": mu_stats(Z_before),
        "after_pin_bypass_plus_RC": mu_stats(Z_after),
        "note": "mu_min=-0.201@86MHz is Zpin=jwL (caps on supply side of choke only).",
    }

    pa = term_vcc1(n3, Z_after)

    # --- UHF match (EVB): Lfeed 23n shunt, 35p shunt, 2.2n series, 27p shunt, 100p series, 1.8p shunt
    uhf_secs = [
        ("shunt", 1 / (1j * w * 23e-9)),
        ("shunt", 1j * w * 35e-12),
        ("series", 1j * w * 2.2e-9),
        ("shunt", 1j * w * 27e-12),
        ("series", 1 / (1j * w * 100e-12)),
        ("shunt", 1j * w * 1.8e-12),
    ]
    A, B, C, D = abcd_cascade(w, uhf_secs)
    match_uhf = abcd_to_network(freq, A, B, C, D)
    A, B, C, D = abcd_cascade(w, uhf_secs[1:])
    match_body_uhf = abcd_to_network(freq, A, B, C, D)
    A, B, C, D = abcd_cascade(w, uhf_secs[:1])
    lfeed_uhf = abcd_to_network(freq, A, B, C, D)

    # --- VHF match (Design C-ish): 2x56n choke, 180p, 9.1n, 180p, 20n||33n series-ish, 20p, 30p
    # Netlist order from PA pin: L7|| with C20||C21, L8, then L9/L10/C24 ladder — use schematic-driven ladder:
    # U2.9/10 -- C20||C21 shunt -- L8 series -- (C24 shunt + L9/L10) -- C26 shunt -- C27 series approx
    # Simplified Design-B style used for bookkeeping:
    vhf_secs = [
        ("shunt", 1 / (1j * w * 112e-9)),  # 2x56 nH choke to rail
        ("shunt", 1j * w * 180e-12),
        ("series", 1j * w * 9.1e-9),
        ("shunt", 1j * w * 180e-12),
        ("series", 1j * w * (20e-9 + 33e-9) / 2),  # placeholder series L
        ("shunt", 1j * w * 20e-12),
        ("series", 1 / (1j * w * 30e-12)),
    ]
    A, B, C, D = abcd_cascade(w, vhf_secs)
    match_vhf = abcd_to_network(freq, A, B, C, D)

    def cascade_table(pa_n, match_n, body_n, lfeed_n, f_mhz, band):
        gt_pa = s21_db(pa_n, f_mhz)
        gt_full = s21_db(pa_n ** match_n, f_mhz)
        # Wrong bookkeeping: bare 3-port S21 (VCC1=50) — reproduces the false 4.3 dB story
        i = int(np.argmin(np.abs(n3.f / 1e6 - f_mhz)))
        bare_s21 = float(20 * np.log10(np.abs(n3.s[i, 2, 0]) + 1e-30))
        i_lf = int(np.argmin(np.abs(n3.f / 1e6 - 86)))
        bare_lf = float(20 * np.log10(np.abs(n3.s[i_lf, 2, 0]) + 1e-30))
        return {
            "band": band,
            "f_MHz": f_mhz,
            "PA_GT_dB_VCC1_correct": gt_pa,
            "PA_plus_match_GT_dB": gt_full,
            "match_effective_IL_dB": gt_pa - gt_full,
            "Lfeed_50ohm_thru_S21_dB": s21_db(lfeed_n, f_mhz),
            "Lfeed_note": "shunt choke; |S21|<=0 expected; any +dB is numerical/roundoff only",
            "match_body_50ohm_thru_IL_dB": -s21_db(body_n, f_mhz),
            "match_body_50ohm_thru_note": "NOT PA load-line IL; body is not a 50 ohm network",
            "false_attribution_bare3port_S21_roll_off_dB": bare_lf - bare_s21,
            "false_attribution_note": (
                "Bare P1->P3 S21 with VCC1=50 ohm falls ~4 dB from LF to 435 MHz; "
                "that is PA gain shape, not match_body loss."
            ),
        }

    uhf_435 = cascade_table(pa, match_uhf, match_body_uhf, lfeed_uhf, 435, "UHF")
    vhf_145 = cascade_table(pa, match_vhf, match_vhf, lfeed_uhf, 145, "VHF")

    # Switch-state IL bookkeeping (datasheet-ish constants; not layout EM)
    switch_states = {
        "UHF_TX": {
            "path": "RFIC -> input LPF -> U5 T/R -> U11 PE42820 -> U1 -> match -> U12 -> U4 -> FL1 -> U13 -> U3 -> J1",
            "IL_dB_budget": {
                "input_LPF": 2.0,
                "U5_TR": 0.2,
                "PE42820_U11": 0.5,
                "U6_U7_note": 0.6,
                "FL1_LFCN": 1.1,
                "U13": 0.5,
                "PE42820_U12_U4": 0.5,
            },
        },
        "VHF_TX": {
            "path": "RFIC -> input LPF -> U5 T/R -> U11 -> U2 -> VHF match+filter -> U12 -> U4 -> U3 -> J1",
            "IL_dB_budget": {
                "input_LPF": 2.0,
                "U5_TR": 0.2,
                "PE42820_U11": 0.5,
                "VHF_elliptic_filter": 1.5,
                "PE42820_U12_U4": 0.5,
                "U13_coupler_path": 0.5,
            },
        },
        "UHF_RX": {
            "path": "J1 -> U3 -> U4 -> FL1/UHF -> U5 RX -> RFIC",
            "note": "PA off; stability N/A at PA ports",
        },
        "VHF_RX": {
            "path": "J1 -> U3 -> U4 -> VHF filter -> U5 RX -> RFIC",
            "note": "PA off; stability N/A at PA ports",
        },
    }

    out = {
        "stability_mu": stability,
        "cascade_UHF_435MHz": uhf_435,
        "cascade_VHF_145MHz": vhf_145,
        "switch_states": switch_states,
        "schematic_fix": {
            "U1_VCC1": "L2 + pin-side C72 100n || C73 1n + R45 10 ohm + C74 1u RC damper",
            "U2_VCC1": "L22 + pin-side C75 100n || C76 1n + R49 10 ohm + C77 1u RC damper",
        },
    }
    path = RESULTS / "pa_cascade_stability.json"
    path.write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))
    print("Wrote", path)


if __name__ == "__main__":
    main()
