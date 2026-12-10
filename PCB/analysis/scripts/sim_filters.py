#!/usr/bin/env python3
"""VHF elliptic-ish filter + UHF LFCN-490+ S-parameter analysis and Monte Carlo.

Topology from netlist (see common.VHF_FILTER comments).
"""
from __future__ import annotations

import math
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import skrf as rf
from skrf.media import DefinedGammaZ0

from common import (
    FREQ_UHF,
    FREQ_VHF,
    MODELS,
    PART_RF,
    PLOTS,
    RESULTS,
    SPUR_LIMIT_DBC_AT_5W,
    VHF_FILTER,
    dump_json,
    ensure_dirs,
)


def series_rl(media: DefinedGammaZ0, L: float, Q: float, f0: float) -> rf.Network:
    w0 = 2 * math.pi * f0
    R = w0 * L / Q if Q > 0 else 0.0
    return media.inductor(L) ** media.resistor(R)


def shunt_rc(media: DefinedGammaZ0, C: float, Q: float, f0: float) -> rf.Network:
    w0 = 2 * math.pi * f0
    # ESR = 1/(w C Q)
    R = 1.0 / (w0 * C * Q) if Q > 0 and C > 0 else 0.0
    return media.shunt_capacitor(C)  # ESR neglected in shunt path for first order; flagged


def _parallel_series_ports(a: rf.Network, b: rf.Network) -> rf.Network:
    """Parallel connection of two series 2-ports via Y-parameter sum."""
    out = a.copy()
    out.y = a.y + b.y
    out.name = f"({a.name or 'a'})||({b.name or 'b'})"
    return out


def build_vhf_filter(freq: rf.Frequency, scale: dict[str, float] | None = None) -> rf.Network:
    scale = scale or {}
    media = DefinedGammaZ0(frequency=freq, z0=50)
    f0 = 150e6

    def L(name):
        return VHF_FILTER[name] * scale.get(name, 1.0)

    def C(name):
        return VHF_FILTER[name] * scale.get(name, 1.0)

    # Input shunt C15
    n = media.shunt_capacitor(C("C15"))
    # (L5 || C16)
    n = n ** _parallel_series_ports(
        media.inductor(L("L5")) ** media.resistor(max(2 * math.pi * f0 * L("L5") / PART_RF["L5"]["Q"], 1e-4)),
        media.capacitor(C("C16")),
    )
    n = n ** media.shunt_capacitor(C("C17"))
    n = n ** _parallel_series_ports(
        media.inductor(L("L6")) ** media.resistor(max(2 * math.pi * f0 * L("L6") / PART_RF["L6"]["Q"], 1e-4)),
        media.capacitor(C("C18")),
    )
    n = n ** media.shunt_capacitor(C("C19"))
    n = n ** _parallel_series_ports(
        media.inductor(L("L7")) ** media.resistor(max(2 * math.pi * f0 * L("L7") / PART_RF["L7"]["Q"], 1e-4)),
        media.capacitor(C("C20")),
    )
    n = n ** media.shunt_capacitor(C("C21"))
    n.name = "VHF_harmonic_filter"
    return n


def band_stats(ntwk: rf.Network, f1: float, f2: float) -> dict:
    f = ntwk.f
    m = (f >= f1) & (f <= f2)
    s21 = ntwk.s_db[m, 1, 0]
    s11 = ntwk.s_db[m, 0, 0]
    return {
        "IL_max_dB": float(np.max(-s21)),
        "IL_min_dB": float(np.min(-s21)),
        "IL_mean_dB": float(np.mean(-s21)),
        "RL_min_dB": float(np.min(-s11)),
        "RL_mean_dB": float(np.mean(-s11)),
    }


def harmonic_rejection(ntwk: rf.Network, f1: float, f2: float) -> dict:
    f = ntwk.f
    m = (f >= f1) & (f <= f2)
    s21 = ntwk.s_db[m, 1, 0]
    return {
        "rej_min_dB": float(np.min(-s21)),
        "rej_mean_dB": float(np.mean(-s21)),
    }


def monte_carlo(freq: rf.Frequency, n: int = 300, seed: int = 42) -> dict:
    rng = np.random.default_rng(seed)
    parts = ["C15", "C16", "C17", "C18", "C19", "C20", "C21", "L5", "L6", "L7"]
    tols = {p: PART_RF[p]["tol"] for p in parts}
    pass_il = 0
    pass_h2 = 0
    pass_h3 = 0
    ils = []
    h2s = []
    h3s = []
    for _ in range(n):
        scale = {p: 1.0 + float(rng.uniform(-tols[p], tols[p])) for p in parts}
        ntw = build_vhf_filter(freq, scale)
        st = band_stats(ntw, *FREQ_VHF)
        h2 = harmonic_rejection(ntw, 260e6, 350e6)
        h3 = harmonic_rejection(ntw, 390e6, 525e6)
        ils.append(st["IL_max_dB"])
        h2s.append(h2["rej_min_dB"])
        h3s.append(h3["rej_min_dB"])
        if st["IL_max_dB"] < 1.0:
            pass_il += 1
        # Need rejection >= -SPUR_LIMIT_DBC (~73 dBc) ideally; report vs 60 dBc design target too
        if h2["rej_min_dB"] >= 40:
            pass_h2 += 1
        if h3["rej_min_dB"] >= 40:
            pass_h3 += 1
    return {
        "n": n,
        "yield_IL_lt_1dB": pass_il / n,
        "yield_H2_gt_40dB": pass_h2 / n,
        "yield_H3_gt_40dB": pass_h3 / n,
        "IL_max_p95_dB": float(np.percentile(ils, 95)),
        "H2_min_p5_dB": float(np.percentile(h2s, 5)),
        "H3_min_p5_dB": float(np.percentile(h3s, 5)),
        "spur_limit_dbc_vs_5W": SPUR_LIMIT_DBC_AT_5W,
        "note": "40 dB rejection yield is a design target; ETSI -36 dBm absolute needs PA harmonic content known",
    }


def plot_filter(ntwk: rf.Network, title: str, path: Path) -> None:
    fig, ax = plt.subplots(2, 1, figsize=(9, 7), sharex=True)
    f_mhz = ntwk.f / 1e6
    ax[0].plot(f_mhz, ntwk.s_db[:, 1, 0], label="S21")
    ax[0].axvspan(130, 175, color="C0", alpha=0.15, label="VHF")
    ax[0].axvspan(400, 480, color="C1", alpha=0.15, label="UHF")
    ax[0].set_ylabel("S21 (dB)")
    ax[0].set_ylim(-80, 5)
    ax[0].grid(True, alpha=0.3)
    ax[0].legend(loc="lower right")
    ax[0].set_title(title)
    ax[1].plot(f_mhz, ntwk.s_db[:, 0, 0], label="S11", color="C3")
    ax[1].set_xlabel("Frequency (MHz)")
    ax[1].set_ylabel("S11 (dB)")
    ax[1].set_ylim(-40, 5)
    ax[1].grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def main() -> None:
    ensure_dirs()
    freq = rf.Frequency(start=10, stop=2000, npoints=1991, unit="MHz")
    vhf = build_vhf_filter(freq)
    vhf.write_touchstone(str(RESULTS / "vhf_filter"))
    plot_filter(vhf, "VHF harmonic filter (schematic, ideal L/C + assumed Q)", PLOTS / "vhf_filter_sparams.png")

    lfcn_path = MODELS / "LFCN-490+_datasheet_approx.s2p"
    if not lfcn_path.exists():
        from build_models import main as build_main

        build_main()
    uhf = rf.Network(str(lfcn_path))
    # resample to common grid if needed
    uhf_r = uhf.interpolate(freq)
    plot_filter(uhf_r, "UHF path LFCN-490+ (datasheet IL table, zero-phase)", PLOTS / "uhf_lfcn490_sparams.png")

    # Cascade VHF filter + coupler mainline (order: PA->switch->filter->coupler->J1)
    coup = rf.Network(str(MODELS / "RDC-20-52-10W+_mainline_approx.s2p")).interpolate(freq)
    vhf_chain = vhf ** coup
    plot_filter(vhf_chain, "VHF filter + RDC mainline", PLOTS / "vhf_filter_plus_coupler.png")

    summary = {
        "vhf_passband": band_stats(vhf, *FREQ_VHF),
        "vhf_H2_260_350": harmonic_rejection(vhf, 260e6, 350e6),
        "vhf_H3_390_525": harmonic_rejection(vhf, 390e6, 525e6),
        "uhf_passband": band_stats(uhf_r, *FREQ_UHF),
        "uhf_H2_800_960": harmonic_rejection(uhf_r, 800e6, 960e6),
        "uhf_H3_1200_1440": harmonic_rejection(uhf_r, 1200e6, 1440e6),
        "monte_carlo": monte_carlo(freq, n=300),
        "srf_check": {
            k: {
                "srf_mhz": PART_RF[k].get("srf_mhz"),
                "ok_vs_3rd_vhf": (PART_RF[k].get("srf_mhz") or 0) > 525,
                "src": PART_RF[k].get("src"),
            }
            for k in ("L5", "L6", "L7", "L3", "L4")
        },
        "model_notes": [
            "VHF topology from netlist parallel L||C branches",
            "No vendor inductor S-params; Q/ESR assumed (see PART_RF)",
            "LFCN from datasheet IL table; Mini-Circuits ZIP HTTP 403",
        ],
    }
    dump_json(RESULTS / "filters.json", summary)
    print(json_summary(summary))


def json_summary(summary: dict) -> str:
    import json

    return json.dumps(
        {
            "vhf_IL_max": summary["vhf_passband"]["IL_max_dB"],
            "vhf_H2": summary["vhf_H2_260_350"],
            "vhf_H3": summary["vhf_H3_390_525"],
            "uhf_IL_max": summary["uhf_passband"]["IL_max_dB"],
            "MC": summary["monte_carlo"],
        },
        indent=2,
    )


if __name__ == "__main__":
    main()
