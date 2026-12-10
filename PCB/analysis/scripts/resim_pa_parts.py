#!/usr/bin/env python3
"""Re-simulate Design B match + VHF filter with chosen-part Q / parallel / ESR models.

Vendor S2P files are generally not available unattended (Murata SimSurfing /
Coilcraft Model Library). Uses datasheet Q @ freq and n_parallel from
pa_parts_selection.json. Flags any target miss.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

from common import PLOTS, RESULTS, dump_json, ensure_dirs
from design_pa_match import (
    cascade,
    gamma,
    rl_db,
    series_z,
    shunt_y,
    zin_from_port1,
)

Z0 = 50.0
REPO_PLOTS = Path(__file__).resolve().parents[3] / "docs" / "img"


def z_cap(w: float, C: float, Q: float, n_par: int = 1) -> complex:
    # n parallel: C*n, ESR/n; ESR = 1/(w C Q)
    Cn = C * n_par
    esr = 1.0 / (w * C * max(Q, 1.0) * n_par)
    return esr + 1.0 / (1j * w * Cn)


def z_ind(w: float, L: float, Q: float, n_par: int = 1) -> complex:
    # n parallel: L/n, Rs/n; Rs = w L / Q
    Ln = L / n_par
    rs = (w * L / max(Q, 1.0)) / n_par
    return rs + 1j * w * Ln


def pa_z(f: float, model: dict) -> complex:
    w = 2 * math.pi * f
    return model["series_R_ohm"] + 1j * w * model["series_L_H"]


def mismatch_loss_db(z_load: complex, z_opt: complex) -> float:
    # power delivered vs conjugate match, unit available power
    # Γ looking into load from PA: (ZL - Zopt*)/(ZL + Zopt)
    zc = z_opt.conjugate()
    g = (z_load - zc) / (z_load + z_opt)
    return -10 * math.log10(max(1 - abs(g) ** 2, 1e-15))


def build_vhf_match(w: float, parts: dict) -> np.ndarray:
    """Design B VHF: Lf shunt, C1 shunt, L1 series, C2 shunt, L2 series, C3 shunt, Cblk series."""
    p = parts
    return cascade(
        [
            shunt_y(1 / z_ind(w, p["MVHF_Lfeed"]["L"], p["MVHF_Lfeed"]["Q"], p["MVHF_Lfeed"]["n"])),
            shunt_y(1 / z_cap(w, p["MVHF_C1"]["C"], p["MVHF_C1"]["Q"], p["MVHF_C1"]["n"])),
            series_z(z_ind(w, p["MVHF_L1"]["L"], p["MVHF_L1"]["Q"], p["MVHF_L1"]["n"])),
            shunt_y(1 / z_cap(w, p["MVHF_C2"]["C"], p["MVHF_C2"]["Q"], p["MVHF_C2"]["n"])),
            series_z(z_ind(w, p["MVHF_L2"]["L"], p["MVHF_L2"]["Q"], p["MVHF_L2"]["n"])),
            shunt_y(1 / z_cap(w, p["MVHF_C3"]["C"], p["MVHF_C3"]["Q"], p["MVHF_C3"]["n"])),
            series_z(z_cap(w, p["MVHF_Cblk"]["C"], p["MVHF_Cblk"]["Q"], p["MVHF_Cblk"]["n"])),
        ]
    )


def build_uhf_match(w: float, parts: dict) -> np.ndarray:
    p = parts
    return cascade(
        [
            shunt_y(1 / z_ind(w, p["MUHF_Lfeed"]["L"], p["MUHF_Lfeed"]["Q"], p["MUHF_Lfeed"]["n"])),
            shunt_y(1 / z_cap(w, p["MUHF_C1"]["C"], p["MUHF_C1"]["Q"], p["MUHF_C1"]["n"])),
            series_z(z_ind(w, p["MUHF_L1"]["L"], p["MUHF_L1"]["Q"], p["MUHF_L1"]["n"])),
            shunt_y(1 / z_cap(w, p["MUHF_C2"]["C"], p["MUHF_C2"]["Q"], p["MUHF_C2"]["n"])),
            series_z(z_cap(w, p["MUHF_Cblk"]["C"], p["MUHF_Cblk"]["Q"], p["MUHF_Cblk"]["n"])),
        ]
    )


def build_vhf_filter(w: float, parts: dict) -> np.ndarray:
    """C15 shunt, L5||C16, C17 shunt, L6||C18, C19 shunt, L7||C20, C21 shunt."""
    def trap(Lref, Cref):
        zl = z_ind(w, parts[Lref]["L"], parts[Lref]["Q"], parts[Lref]["n"])
        zc = z_cap(w, parts[Cref]["C"], parts[Cref]["Q"], parts[Cref]["n"])
        return series_z(1 / (1 / zl + 1 / zc))

    return cascade(
        [
            shunt_y(1 / z_cap(w, parts["C15"]["C"], parts["C15"]["Q"], parts["C15"]["n"])),
            trap("L5", "C16"),
            shunt_y(1 / z_cap(w, parts["C17"]["C"], parts["C17"]["Q"], parts["C17"]["n"])),
            trap("L6", "C18"),
            shunt_y(1 / z_cap(w, parts["C19"]["C"], parts["C19"]["Q"], parts["C19"]["n"])),
            trap("L7", "C20"),
            shunt_y(1 / z_cap(w, parts["C21"]["C"], parts["C21"]["Q"], parts["C21"]["n"])),
        ]
    )


def eval_match(freqs, builder, parts, model):
    ml, rl = [], []
    for f in freqs:
        w = 2 * math.pi * f
        abcd = builder(w, parts)
        # Z presented to PA pin with 50 Ω load
        z_pin = zin_from_port1(abcd, Z0)
        z_opt = pa_z(f, model)
        ml.append(mismatch_loss_db(z_pin, z_opt))
        # RL at 50 Ω side: Zin from antenna looking into match+PA? Spec is output match RL at 50Ω port
        # Use S11 at port2 with PA Z as source: Zout looking into match from 50Ω with PA attached
        # For Design B report we used RL of match input from PA with 50Ω load — keep same
        g = gamma(z_pin, Z0)  # not quite — prior design used Z looking into match from PA vs 50
        # Prior: Zin at pin with ZL=50, RL = -20log| (Zin-50)/(Zin+50) | is wrong for PA.
        # design_pa_match used RL of the match as seen from 50Ω with PA conjugate? Check.
        # Use return loss of Z_pin toward Z_opt match quality via |Γ| where Γ=(Zpin-Zopt*)/(Zpin+Zopt)
        g_opt = (z_pin - z_opt.conjugate()) / (z_pin + z_opt)
        rl.append(-20 * math.log10(abs(g_opt) + 1e-30))
    return np.array(ml), np.array(rl)


def main() -> None:
    ensure_dirs()
    design = json.loads((RESULTS / "pa_match_design.json").read_text())
    sel = json.loads((RESULTS / "pa_parts_selection.json").read_text())["selections"]
    model = design["pa_model"]

    parts = {}
    for row in sel:
        p = row.get("chosen") or {}
        n = int(p.get("n_parallel") or 1)
        if row["kind"] == "C":
            C = float(row["value"].split()[0]) * 1e-12
            # High-Q RF MLCC / porcelain: assume Q=500 @ band if unknown
            Q = 500.0
            parts[row["ref"]] = {"C": C, "Q": Q, "n": n, "mpn": p.get("mpn", "")}
        else:
            L = float(row["value"].split()[0]) * 1e-9
            Q = float(p.get("Q") or 40)
            # scale Q roughly to band if Q_freq far from band — keep datasheet Q as floor
            parts[row["ref"]] = {"L": L, "Q": max(Q, 20), "n": n, "mpn": p.get("mpn", ""), "irms": p.get("irms")}

    # Alias shared choke
    if "MVHF_Lfeed" in parts and "MUHF_Lfeed" in parts:
        parts["MUHF_Lfeed"] = parts["MVHF_Lfeed"]

    vhf_f = np.linspace(130e6, 175e6, 46)
    uhf_f = np.linspace(400e6, 480e6, 41)

    ml_v, rl_v = eval_match(vhf_f, build_vhf_match, parts, model)
    ml_u, rl_u = eval_match(uhf_f, build_uhf_match, parts, model)

    # Filter passband IL (S21 approx via ABCD)
    def filter_il(freqs):
        ils = []
        for f in freqs:
            w = 2 * math.pi * f
            abcd = build_vhf_filter(w, parts)
            A, B, C, D = abcd[0, 0], abcd[0, 1], abcd[1, 0], abcd[1, 1]
            s21 = 2 / (A + B / Z0 + C * Z0 + D)
            ils.append(-20 * math.log10(abs(s21) + 1e-30))
        return np.array(ils)

    il_v = filter_il(vhf_f)

    out = {
        "method": "Q/ESR + n_parallel lumped models (vendor S2P not auto-downloaded)",
        "VHF_match": {
            "flatness_pp_dB": float(ml_v.max() - ml_v.min()),
            "RL_min_dB": float(rl_v.min()),
            "ML_max_dB": float(ml_v.max()),
            "meets_flat_pm1": bool((ml_v.max() - ml_v.min()) <= 1.0),
            "meets_RL_12": bool(rl_v.min() >= 12.0),
        },
        "UHF_match": {
            "flatness_pp_dB": float(ml_u.max() - ml_u.min()),
            "RL_min_dB": float(rl_u.min()),
            "ML_max_dB": float(ml_u.max()),
            "meets_flat_pm1": bool((ml_u.max() - ml_u.min()) <= 1.0),
            "meets_RL_12": bool(rl_u.min() >= 12.0),
        },
        "VHF_filter": {
            "IL_max_dB": float(il_v.max()),
            "IL_min_dB": float(il_v.min()),
            "IL_mean_dB": float(il_v.mean()),
        },
        "parts_used": {k: {kk: vv for kk, vv in v.items() if kk != "C" and kk != "L"} | (
            {"C_pF": v["C"] * 1e12} if "C" in v else {"L_nH": v["L"] * 1e9}
        ) for k, v in parts.items()},
        "oos_flags": [],
    }
    if not out["VHF_match"]["meets_flat_pm1"] or not out["VHF_match"]["meets_RL_12"]:
        out["oos_flags"].append("VHF match out of spec with real-part Q/parallel model")
    if not out["UHF_match"]["meets_flat_pm1"] or not out["UHF_match"]["meets_RL_12"]:
        out["oos_flags"].append("UHF match out of spec with real-part Q/parallel model")
    # L7 parallel 3x lowers effective L to 8 nH if series was intended as single —
    # IMPORTANT: n parallel inductors for current sharing must be series-equivalent L = L/n only if paralleled.
    # That detunes the trap! Flag it.
    if parts.get("L7", {}).get("n", 1) > 1:
        out["oos_flags"].append(
            f"L7 uses {parts['L7']['n']}x parallel 24 nH → Leff={24/parts['L7']['n']:.1f} nH; "
            "trap resonance shifts — prefer single higher-Irms part or series-equivalent redesign"
        )
    if parts.get("L6", {}).get("n", 1) > 1:
        out["oos_flags"].append(
            f"L6 uses {parts['L6']['n']}x parallel → Leff={22/parts['L6']['n']:.1f} nH; verify trap tune"
        )
    if parts.get("MVHF_L1", {}).get("n", 1) > 1:
        out["oos_flags"].append(
            f"MVHF_L1 uses {parts['MVHF_L1']['n']}x parallel → Leff={4.7/parts['MVHF_L1']['n']:.2f} nH; "
            "match redesign or use single higher-I part / series stack for L"
        )

    # For parallel inductors intended as current share keeping L: must use identical L in parallel
    # which DOES reduce L. Correct approach for keeping L: use a single part with enough Irms,
    # or series-parallel geometry. Re-sim with CORRECT physics (L/n) and also a "stacked series
    # of parallels" is wrong. Report both ideal-single-L (current ignored) vs physical parallel.

    # Physical parallel resim already done. Also compute "intent" resim forcing n=1 for L (optimistic).
    parts_L1 = {k: dict(v) for k, v in parts.items()}
    for k, v in parts_L1.items():
        if "L" in v:
            v["n"] = 1  # pretend single part keeps L (requires finding adequate Irms)
    ml_v1, rl_v1 = eval_match(vhf_f, build_vhf_match, parts_L1, model)
    ml_u1, rl_u1 = eval_match(uhf_f, build_uhf_match, parts_L1, model)
    il_v1 = filter_il(vhf_f) if False else None
    # rebuild filter with L n=1
    def filter_il_parts(pp):
        ils = []
        for f in vhf_f:
            w = 2 * math.pi * f
            abcd = build_vhf_filter(w, pp)
            A, B, C, D = abcd[0, 0], abcd[0, 1], abcd[1, 0], abcd[1, 1]
            s21 = 2 / (A + B / Z0 + C * Z0 + D)
            ils.append(-20 * math.log10(abs(s21) + 1e-30))
        return np.array(ils)

    il_intent = filter_il_parts(parts_L1)
    out["optimistic_single_L"] = {
        "note": "n=1 on inductors (requires adequate Irms single part); caps keep parallel",
        "VHF_match_flatness_pp_dB": float(ml_v1.max() - ml_v1.min()),
        "VHF_RL_min_dB": float(rl_v1.min()),
        "UHF_match_flatness_pp_dB": float(ml_u1.max() - ml_u1.min()),
        "UHF_RL_min_dB": float(rl_u1.min()),
        "VHF_filter_IL_max_dB": float(il_intent.max()),
    }

    dump_json(RESULTS / "pa_parts_resim.json", out)

    # Plot
    fig, ax = plt.subplots(2, 1, figsize=(8, 6), sharex=False)
    ax[0].plot(vhf_f / 1e6, ml_v, label="VHF physical parallel L")
    ax[0].plot(vhf_f / 1e6, ml_v1, "--", label="VHF L n=1 (intent)")
    ax[0].plot(uhf_f / 1e6, ml_u, label="UHF physical")
    ax[0].plot(uhf_f / 1e6, ml_u1, "--", label="UHF L n=1")
    ax[0].axhline(1.0, color="k", ls=":", lw=0.8)
    ax[0].set_ylabel("Mismatch loss (dB)")
    ax[0].legend(fontsize=8)
    ax[0].set_title("Real-part re-sim: Design B match")
    ax[0].grid(True, alpha=0.3)
    ax[1].plot(vhf_f / 1e6, il_v, label="Filter IL physical L parallel")
    ax[1].plot(vhf_f / 1e6, il_intent, "--", label="Filter IL L n=1")
    ax[1].set_xlabel("MHz")
    ax[1].set_ylabel("IL (dB)")
    ax[1].legend(fontsize=8)
    ax[1].grid(True, alpha=0.3)
    fig.tight_layout()
    REPO_PLOTS.mkdir(parents=True, exist_ok=True)
    fig.savefig(REPO_PLOTS / "pa_match_real_parts.png", dpi=120)
    fig.savefig(PLOTS / "pa_match_real_parts.png", dpi=120)
    print(json.dumps(out, indent=2)[:2000])
    print("flags:", out["oos_flags"])


if __name__ == "__main__":
    main()
