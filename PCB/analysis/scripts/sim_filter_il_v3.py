#!/usr/bin/env python3
"""Rev3: VHF passband IL breakdown + retune proposal (E12/E24, pad C)."""
from __future__ import annotations

import math

import numpy as np
import skrf as rf
from skrf.media import DefinedGammaZ0

from common import FREQ_VHF, PLOTS, RESULTS, VHF_FILTER, dump_json, ensure_dirs
from sim_filters import _parallel_series_ports, build_vhf_filter


def s21_db(n: rf.Network) -> np.ndarray:
    return 20 * np.log10(np.abs(n.s[:, 1, 0]) + 1e-30)


def s11_db(n: rf.Network) -> np.ndarray:
    return 20 * np.log10(np.abs(n.s[:, 0, 0]) + 1e-30)


def band_mask(freq: rf.Frequency, lo: float, hi: float) -> np.ndarray:
    return (freq.f >= lo) & (freq.f <= hi)


def il_of(n: rf.Network, lo: float, hi: float) -> dict:
    m = band_mask(n.frequency, lo, hi)
    il = -s21_db(n)[m]
    rl = -s11_db(n)[m]
    return {"IL_max": float(il.max()), "IL_mean": float(il.mean()), "RL_min": float(rl.min())}


def build_filter_values(freq: rf.Frequency, vals: dict, q_l: float = 48.0, pad_c: float = 0.2e-12) -> rf.Network:
    """vals keys like VHF_FILTER; pad_c added to every shunt C (estimate)."""
    media = DefinedGammaZ0(frequency=freq, z0=50)
    f0 = 150e6

    def ql(L):
        return max(2 * math.pi * f0 * L / q_l, 1e-4)

    c15 = vals["C15"] + pad_c
    c17 = vals["C17"] + pad_c
    c19 = vals["C19"] + pad_c
    c21 = vals["C21"] + pad_c
    n = media.shunt_capacitor(c15)
    n = n ** _parallel_series_ports(
        media.inductor(vals["L5"]) ** media.resistor(ql(vals["L5"])),
        media.capacitor(vals["C16"]),
    )
    n = n ** media.shunt_capacitor(c17)
    n = n ** _parallel_series_ports(
        media.inductor(vals["L6"]) ** media.resistor(ql(vals["L6"])),
        media.capacitor(vals["C18"]),
    )
    n = n ** media.shunt_capacitor(c19)
    n = n ** _parallel_series_ports(
        media.inductor(vals["L7"]) ** media.resistor(ql(vals["L7"])),
        media.capacitor(vals["C20"]),
    )
    n = n ** media.shunt_capacitor(c21)
    n.name = "vhf"
    return n


def mismatch_loss_db(rl_db: float) -> float:
    """Mismatch loss from RL: ML = -10*log10(1-|Γ|^2), |Γ|=10^(-RL/20)."""
    g = 10 ** (-rl_db / 20)
    return -10 * math.log10(max(1 - g * g, 1e-12))


def main() -> None:
    ensure_dirs()
    freq = rf.Frequency(start=100, stop=200, npoints=401, unit="MHz")
    lo, hi = FREQ_VHF
    vhf = build_vhf_filter(freq)
    base = il_of(vhf, lo, hi)

    # Dissipation-only: same network but with very high Q (almost lossless) → IL ≈ mismatch
    lossless_vals = dict(VHF_FILTER)
    vhf_hiq = build_filter_values(freq, lossless_vals, q_l=5000.0, pad_c=0.0)
    hiq = il_of(vhf_hiq, lo, hi)
    # With high Q, remaining IL is mostly mismatch (+ tiny residual)
    mismatch_approx = mismatch_loss_db(base["RL_min"])
    # Total IL ≈ dissipative + mismatch; dissipative ≈ IL_mean - mismatch_at_mean_RL
    mismatch_mean = mismatch_loss_db(max(base["RL_min"], 1e-3))  # use min RL as worst mismatch contribution
    # Better: per-frequency
    m = band_mask(vhf.frequency, lo, hi)
    gamma = np.abs(vhf.s[m, 0, 0])
    ml = -10 * np.log10(np.maximum(1 - gamma**2, 1e-12))
    il = -s21_db(vhf)[m]
    diss = il - ml
    u3 = 0.30
    u4 = 0.30
    u2 = 0.25  # coupler mainline typ from RDC DS ~0.2–0.3

    breakdown = {
        "filter_IL_max_dB": base["IL_max"],
        "filter_IL_mean_dB": base["IL_mean"],
        "filter_RL_min_dB": base["RL_min"],
        "mismatch_loss_at_RLmin_dB": float(ml.max()),
        "mismatch_loss_mean_dB": float(ml.mean()),
        "dissipation_mean_dB": float(diss.mean()),
        "dissipation_max_dB": float(diss.max()),
        "U3_IL_dB": u3,
        "U4_IL_dB": u4,
        "U2_mainline_IL_dB": u2,
        "TX_chain_IL_estimate_mean_dB": float(base["IL_mean"] + u3 + u4 + u2),
        "note_RL": "RL min 14.3 dB is essentially independent of assumed Q in rev2 → tune values, not only Q",
        "hiQ_check_IL_max": hiq["IL_max"],
        "hiQ_check_RL_min": hiq["RL_min"],
    }

    # Retune search: E12/E24 around nominal, minimize IL_max subject to RL_min>=20
    e24_scale = np.array(
        [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]
    )

    def nearest_e24(x: float, decade: float) -> float:
        # x in absolute units; decade e.g. 1e-12 for pF
        n = x / decade
        # find decades
        exp = 10 ** math.floor(math.log10(max(n, 1e-30)))
        mant = n / exp
        best = min(e24_scale, key=lambda s: abs(s - mant))
        return best * exp * decade

    # Coarse grid on shunt caps ±20% and L ±10%
    best = None
    rng = np.random.default_rng(42)
    for _ in range(800):
        trial = dict(VHF_FILTER)
        for k in ("C15", "C17", "C19", "C21"):
            trial[k] = VHF_FILTER[k] * float(rng.uniform(0.75, 1.25))
        for k in ("L5", "L6", "L7"):
            trial[k] = VHF_FILTER[k] * float(rng.uniform(0.9, 1.1))
        # snap to E24
        for k in ("C15", "C17", "C19", "C21", "C16", "C18", "C20"):
            trial[k] = nearest_e24(trial[k], 1e-12)
        for k in ("L5", "L6", "L7"):
            trial[k] = nearest_e24(trial[k], 1e-9)
        n = build_filter_values(freq, trial, q_l=48.0, pad_c=0.2e-12)
        st = il_of(n, lo, hi)
        if st["RL_min"] < 20.0:
            continue
        score = st["IL_max"]
        if best is None or score < best["IL_max"]:
            best = {**st, "values": trial}

    # If none met RL>=20, report best RL
    if best is None:
        best_rl = None
        for _ in range(400):
            trial = dict(VHF_FILTER)
            for k in ("C15", "C17", "C19", "C21"):
                trial[k] = nearest_e24(VHF_FILTER[k] * float(rng.uniform(0.7, 1.3)), 1e-12)
            for k in ("L5", "L6", "L7"):
                trial[k] = nearest_e24(VHF_FILTER[k] * float(rng.uniform(0.85, 1.15)), 1e-9)
            n = build_filter_values(freq, trial, q_l=48.0, pad_c=0.2e-12)
            st = il_of(n, lo, hi)
            if best_rl is None or st["RL_min"] > best_rl["RL_min"]:
                best_rl = {**st, "values": trial}
        proposal = {"status": "no_candidate_RL_ge_20", "best_RL_attempt": best_rl}
    else:
        proposal = {
            "status": "ok",
            "IL_max_dB": best["IL_max"],
            "IL_mean_dB": best["IL_mean"],
            "RL_min_dB": best["RL_min"],
            "values": {k: best["values"][k] for k in VHF_FILTER},
            "values_readable": {
                **{k: f"{best['values'][k]*1e12:.2f} pF" for k in ("C15", "C16", "C17", "C18", "C19", "C20", "C21")},
                **{k: f"{best['values'][k]*1e9:.2f} nH" for k in ("L5", "L6", "L7")},
            },
            "pad_C_estimate_pF": 0.2,
            "note": "Proposal only — schematic not edited",
        }

    dump_json(
        RESULTS / "filter_il_breakdown_v3.json",
        {"breakdown": breakdown, "retune_proposal": proposal},
    )
    print("IL breakdown", breakdown)
    print("proposal", proposal.get("status"), proposal.get("RL_min_dB"), proposal.get("IL_max_dB"))


if __name__ == "__main__":
    main()
