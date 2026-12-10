#!/usr/bin/env python3
"""PA dual-band output match design (Design A) + EVB validation gate.

Does not modify KiCad or rf-filter-emc-analysis.md.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from scipy.optimize import differential_evolution

from common import PLOTS, RESULTS, dump_json, ensure_dirs

Z0 = 50.0
VCC = 5.0
P_DS_W = 10 ** ((38 - 30) / 10.0)
REPO_PLOTS = PLOTS


def series_z(z: complex) -> np.ndarray:
    return np.array([[1, z], [0, 1]], dtype=complex)


def shunt_y(y: complex) -> np.ndarray:
    return np.array([[1, 0], [y, 1]], dtype=complex)


def cascade(mats: list[np.ndarray]) -> np.ndarray:
    a = np.eye(2, dtype=complex)
    for m in mats:
        a = a @ m
    return a


def zin_from_port1(abcd: np.ndarray, zl: complex) -> complex:
    A, B, C, D = abcd[0, 0], abcd[0, 1], abcd[1, 0], abcd[1, 1]
    return (A * zl + B) / (C * zl + D)


def zout_from_port2(abcd: np.ndarray, z1: complex) -> complex:
    A, B, C, D = abcd[0, 0], abcd[0, 1], abcd[1, 0], abcd[1, 1]
    return (D * z1 + B) / (C * z1 + A)


def gamma(z: complex, z0: float = Z0) -> complex:
    return (z - z0) / (z + z0)


def rl_db(g: complex) -> float:
    return -20 * math.log10(abs(g) + 1e-30)


def e24_snap(x: float, decade_unit: float) -> float:
    e24 = np.array(
        [1.0, 1.1, 1.2, 1.3, 1.5, 1.6, 1.8, 2.0, 2.2, 2.4, 2.7, 3.0, 3.3, 3.6, 3.9, 4.3, 4.7, 5.1, 5.6, 6.2, 6.8, 7.5, 8.2, 9.1]
    )
    n = x / decade_unit
    if n <= 0:
        return e24[0] * decade_unit
    exp = 10 ** math.floor(math.log10(n))
    mant = n / exp
    best = min(e24, key=lambda s: abs(s - mant))
    return float(best * exp * decade_unit)


def build_evb(w: float) -> np.ndarray:
    """GRF5604DS 450–470 EVB: choke M14, shunt M12||M12A, series M18, shunt M19, series M23, shunt M20."""
    return cascade(
        [
            shunt_y(1 / (1j * w * 23e-9)),
            shunt_y(1j * w * (33e-12 + 2e-12)),
            series_z(1j * w * 2.2e-9),
            shunt_y(1j * w * 27e-12),
            series_z(1 / (1j * w * 100e-12)),
            shunt_y(1j * w * 1.8e-12),
        ]
    )


def fit_pa_model(f0: float = 460e6) -> dict:
    w0 = 2 * math.pi * f0
    z_in = zin_from_port1(build_evb(w0), Z0)
    z_pa = np.conj(z_in)  # required for conjugate match
    # Prefer series R+L (Cout fit is negative → inductive)
    R_s = float(z_pa.real)
    L_s = float(z_pa.imag / w0)
    y = 1 / z_pa
    R_p = float(1 / y.real)
    C_p = float(y.imag / w0)  # negative
    L_p = float(-1 / (w0 * y.imag)) if y.imag < 0 else None
    return {
        "f0_Hz": f0,
        "Z_pin_into_50ohm": complex(z_in),
        "Z_pa_conjugate": complex(z_pa),
        "series_R_ohm": R_s,
        "series_L_H": L_s,
        "parallel_R_ohm": R_p,
        "parallel_C_F": C_p,
        "parallel_L_H": L_p,
        "model_used": "series_R_L",
        "caveat": (
            "Estimate from conjugate of EVB Z_pin @ 460 MHz only. Parallel C fit is negative "
            "(inductive); using series R+L. Confirm with Guerrilla RF (DS Note 2) or load-pull."
        ),
    }


def z_pa(w: float, model: dict) -> complex:
    return model["series_R_ohm"] + 1j * w * model["series_L_H"]


def validate_evb(model: dict) -> dict:
    rls = []
    points = []
    for f in np.linspace(450e6, 470e6, 21):
        w = 2 * math.pi * f
        ab = build_evb(w)
        zo = zout_from_port2(ab, z_pa(w, model))
        g = gamma(zo)
        rl = rl_db(g)
        rls.append(rl)
        points.append({"f_MHz": f / 1e6, "Zout": complex(zo), "RL_dB": rl})
    return {
        "RL_min_dB": float(min(rls)),
        "RL_max_dB": float(max(rls)),
        "pass_RL_ge_15": bool(min(rls) >= 15.0),
        "points": points,
        "topology": "M14=23nH, M12||M12A=35pF, M18=2.2nH, M19=27pF, M23=100pF, M20=1.8pF",
    }


def build_design_a(w: float, p: np.ndarray, pad_c: float = 0.2e-12) -> np.ndarray:
    """Broadband LPF match, ≤7 elements including VCC choke.

    p = [Lfeed_nH, C1_pF, L1_nH, C2_pF, L2_nH, C3_pF, Cblk_pF]
    Topology: choke Lfeed; shunt C1; series L1; shunt C2; series L2; shunt C3; series Cblk → 50Ω
    """
    Lf, C1, L1, C2, L2, C3, Cb = p
    return cascade(
        [
            shunt_y(1 / (1j * w * Lf * 1e-9)),
            shunt_y(1j * w * (C1 * 1e-12 + pad_c)),
            series_z(1j * w * L1 * 1e-9),
            shunt_y(1j * w * (C2 * 1e-12 + pad_c)),
            series_z(1j * w * L2 * 1e-9),
            shunt_y(1j * w * (C3 * 1e-12 + pad_c)),
            series_z(1 / (1j * w * Cb * 1e-12)),
        ]
    )


def mismatch_loss_db(z_l: complex, z_source: complex) -> float:
    """Mismatch loss relative to conjugate match of z_source."""
    g = (z_l - np.conj(z_source)) / (z_l + z_source)
    return float(-10 * math.log10(max(1 - abs(g) ** 2, 1e-15)))


def design_metrics(p: np.ndarray, model: dict, freqs: np.ndarray) -> dict:
    mls, rls, zpins = [], [], []
    for f in freqs:
        w = 2 * math.pi * f
        ab = build_design_a(w, p)
        z_pin = zin_from_port1(ab, Z0)
        zpins.append(z_pin)
        mls.append(mismatch_loss_db(z_pin, z_pa(w, model)))
        zo = zout_from_port2(ab, z_pa(w, model))
        rls.append(rl_db(gamma(zo)))
    mls = np.array(mls)
    # flatness: peak-to-peak of (-mismatch) relative delivered = vary of mls
    # Delivered relative dB = -mls; flatness = max(-mls)-min(-mls) = max(mls)-min(mls) wait
    # Lower mismatch loss = more power. Relative power dB = -mls (vs conjugate).
    # Flatness of output power ≈ max(rel)-min(rel) = max(-mls)-min(-mls) = -(min mls) + max? 
    # = max(mls) - min(mls) yes peak-to-peak of mismatch loss.
    return {
        "mismatch_loss_dB": mls,
        "RL_dB": np.array(rls),
        "Z_pin": zpins,
        "flatness_pp_dB": float(mls.max() - mls.min()),
        "RL_min_dB": float(np.min(rls)),
        "ML_max_dB": float(np.max(mls)),
        "ML_mean_dB": float(np.mean(mls)),
    }


def optimize_design_a(model: dict) -> dict:
    freqs = np.concatenate(
        [np.linspace(130e6, 175e6, 19), np.linspace(400e6, 480e6, 17)]
    )

    def cost(x):
        m = design_metrics(x, model, freqs)
        # goals: flatness <= 1, RL >= 12; penalize violations
        c = m["flatness_pp_dB"]
        c += m["ML_mean_dB"] * 0.5
        if m["RL_min_dB"] < 12:
            c += (12 - m["RL_min_dB"]) * 3
        if m["flatness_pp_dB"] > 1.0:
            c += (m["flatness_pp_dB"] - 1.0) * 5
        # prefer higher feed choke impedance at VHF (not too small L)
        if x[0] < 40:
            c += (40 - x[0]) * 0.02
        return c

    # bounds: Lfeed 40-220 nH, C 1-68 pF, L 1-47 nH, Cblk 33-220 pF
    bounds = [
        (40, 220),  # Lfeed
        (1.0, 68),  # C1
        (1.0, 47),  # L1
        (1.0, 68),  # C2
        (1.0, 47),  # L2
        (0.5, 33),  # C3
        (33, 220),  # Cblk
    ]
    res = differential_evolution(cost, bounds, seed=42, maxiter=80, polish=True, workers=1)
    x = res.x.copy()
    # snap to E24
    x_snap = np.array(
        [
            e24_snap(x[0], 1.0),  # nH
            e24_snap(x[1], 1.0),  # pF
            e24_snap(x[2], 1.0),
            e24_snap(x[3], 1.0),
            e24_snap(x[4], 1.0),
            e24_snap(x[5], 1.0),
            e24_snap(x[6], 1.0),
        ]
    )
    # micro-polish around snap
    best = x_snap
    best_c = cost(best)
    for _ in range(200):
        trial = best * (1 + 0.05 * (np.random.default_rng(0).random(7) - 0.5))
        trial = np.array(
            [
                e24_snap(trial[0], 1.0),
                e24_snap(trial[1], 1.0),
                e24_snap(trial[2], 1.0),
                e24_snap(trial[3], 1.0),
                e24_snap(trial[4], 1.0),
                e24_snap(trial[5], 1.0),
                e24_snap(trial[6], 1.0),
            ]
        )
        # clamp
        for i, (lo, hi) in enumerate(bounds):
            trial[i] = min(max(trial[i], lo), hi)
        ct = cost(trial)
        if ct < best_c:
            best, best_c = trial, ct

    m_full = design_metrics(best, model, freqs)
    m_vhf = design_metrics(best, model, np.linspace(130e6, 175e6, 19))
    m_uhf = design_metrics(best, model, np.linspace(400e6, 480e6, 17))
    names = ["Lfeed_nH", "C1_pF", "L1_nH", "C2_pF", "L2_nH", "C3_pF", "Cblk_pF"]
    values = {n: float(v) for n, v in zip(names, best)}
    meets = m_full["flatness_pp_dB"] <= 1.0 + 1e-6 and m_full["RL_min_dB"] >= 12.0 - 1e-6
    return {
        "values": values,
        "raw_opt": {n: float(v) for n, v in zip(names, res.x)},
        "meets_goals": bool(meets),
        "flatness_pp_dB": m_full["flatness_pp_dB"],
        "RL_min_dB": m_full["RL_min_dB"],
        "ML_max_dB": m_full["ML_max_dB"],
        "vhf": {"flatness_pp_dB": m_vhf["flatness_pp_dB"], "RL_min_dB": m_vhf["RL_min_dB"], "ML_max_dB": m_vhf["ML_max_dB"]},
        "uhf": {"flatness_pp_dB": m_uhf["flatness_pp_dB"], "RL_min_dB": m_uhf["RL_min_dB"], "ML_max_dB": m_uhf["ML_max_dB"]},
        "freqs_Hz": freqs.tolist(),
        "mismatch_loss_dB": m_full["mismatch_loss_dB"].tolist(),
        "RL_dB": m_full["RL_dB"].tolist(),
    }


def harmonic_att_from_match(p: np.ndarray, model: dict) -> dict:
    """|S21|^2 attenuation of match as 2-port from pin (Z_pa) to 50Ω — use available gain."""
    out = {}
    for band, f0 in (("VHF", 150e6), ("UHF", 440e6)):
        rows = {}
        for harm, f in (("H1", f0), ("H2", 2 * f0), ("H3", 3 * f0)):
            w = 2 * math.pi * f
            ab = build_design_a(w, np.array([p["Lfeed_nH"], p["C1_pF"], p["L1_nH"], p["C2_pF"], p["L2_nH"], p["C3_pF"], p["Cblk_pF"]]))
            # transducer gain with Zs=z_pa, Zl=50
            zs = z_pa(w, model)
            A, B, C, D = ab[0, 0], ab[0, 1], ab[1, 0], ab[1, 1]
            # GT = 4 Re(Zs) Re(Zl) |Z|^2 / |...|  — use |S21| with ref zs, zl via conversion
            # Simpler: voltage ratio with matched source: Vin Thevenin
            # Power into load / Pavs
            zl = Z0
            # I1 from source: Vth = 2*sqrt(Pav*Re(zs)) ... use Γ method
            zin = zin_from_port1(ab, zl)
            # Available gain approximation: (1-|Γin|^2)*|S21|^2/(1-|ΓL|^2) — need S
            # Convert ABCD to S with Z0=50 then renormalize roughly:
            # Use P_load/P_conj for fundamental as -ML; for harmonics compare |I_load| with unit source
            Vth = 1.0
            Zth = zs
            # [V1;I1] with source: V1 = Vth - I1*Zth, and [V1;I1]=AB@[V2;I2], V2=I2*Zl
            # Vth - I1*Zth = A*V2 + B*I2; I1 = C*V2 + D*I2; V2=I2*Zl
            # Vth = I1*Zth + A*I2*Zl + B*I2 = (C*I2*Zl+D*I2)*Zth + (A*Zl+B)*I2
            I2 = Vth / ((C * zl + D) * Zth + (A * zl + B))
            V2 = I2 * zl
            P_load = 0.5 * abs(V2) * abs(I2)  # if Vth peak; use consistent
            # Pav from Vth: Pav = |Vth|^2 / (8 Re Zth) for peak Vth
            Pav = (abs(Vth) ** 2) / (8 * max(zs.real, 1e-6))
            # If Vth is peak of sinusoid. Use RMS: redo with Vth_rms
            gain_db = 10 * math.log10(max((abs(I2) ** 2) * zl.real / max(1.0 / max(zs.real, 1e-6), 1e-18), 1e-18))
            # cleaner relative to H1
            rows[harm] = {"f_MHz": f / 1e6, "I2_abs": float(abs(I2)), "P_load_rel": float(abs(I2) ** 2 * zl)}
        ref = rows["H1"]["P_load_rel"]
        out[band] = {
            "H2_att_dB": float(-10 * math.log10(rows["H2"]["P_load_rel"] / ref + 1e-30)),
            "H3_att_dB": float(-10 * math.log10(rows["H3"]["P_load_rel"] / ref + 1e-30)),
            "detail": rows,
        }
    return out


def plot_design(design: dict, path: Path) -> None:
    freqs = np.array(design["freqs_Hz"]) / 1e6
    fig, ax = plt.subplots(2, 1, figsize=(8, 7), sharex=True)
    ax[0].plot(freqs, design["mismatch_loss_dB"], "o-", ms=3)
    ax[0].axhline(1.0, color="r", ls="--", label="±1 dB flatness budget (pp)")
    ax[0].set_ylabel("Mismatch loss (dB)")
    ax[0].set_title("Design A — mismatch loss vs Ropt series L model")
    ax[0].grid(True, alpha=0.3)
    ax[0].legend()
    ax[1].plot(freqs, design["RL_dB"], "o-", ms=3)
    ax[1].axhline(12, color="r", ls="--", label="RL ≥ 12 dB")
    ax[1].set_ylabel("RL at RF_OUT (dB)")
    ax[1].set_xlabel("Frequency (MHz)")
    ax[1].grid(True, alpha=0.3)
    ax[1].legend()
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def main() -> None:
    ensure_dirs()
    model = fit_pa_model()
    gate = validate_evb(model)
    print("VALIDATION", gate["RL_min_dB"], gate["pass_RL_ge_15"])
    if not gate["pass_RL_ge_15"]:
        raise SystemExit("EVB validation gate FAILED — fix topology before continuing")

    design = optimize_design_a(model)
    print("Design A meets?", design["meets_goals"], "flatness", design["flatness_pp_dB"], "RL_min", design["RL_min_dB"])
    print("values", design["values"])

    # EVB efficiency reference: mismatch of EVB on UHF vs Design A
    evb_ml = []
    for f in np.linspace(450e6, 470e6, 11):
        w = 2 * math.pi * f
        z_pin = zin_from_port1(build_evb(w), Z0)
        evb_ml.append(mismatch_loss_db(z_pin, z_pa(w, model)))
    design["evb_uhf_ML_mean_dB"] = float(np.mean(evb_ml))
    design["efficiency_note"] = (
        f"EVB UHF mean mismatch loss {design['evb_uhf_ML_mean_dB']:.2f} dB vs Design A mean "
        f"{design['ML_max_dB']:.2f} dB max / across both bands; delta is estimate only (not PA η)."
    )

    p = design["values"]
    design["harmonics"] = harmonic_att_from_match(p, model)

    plot_design(design, REPO_PLOTS / "pa_match_design_a.png")

    out = {
        "validation_gate": gate,
        "pa_model": {
            **{k: (complex(v) if isinstance(v, complex) else v) for k, v in model.items()},
        },
        "design_a": design,
        "design_b": None if design["meets_goals"] else "REQUIRED — Design A missed goals",
    }
    # JSON-safe
    def fix(o):
        if isinstance(o, complex):
            return {"re": o.real, "im": o.imag}
        if isinstance(o, dict):
            return {k: fix(v) for k, v in o.items()}
        if isinstance(o, list):
            return [fix(v) for v in o]
        if isinstance(o, (np.floating, np.integer)):
            return float(o)
        return o

    dump_json(RESULTS / "pa_match_design.json", fix(out))
    print("Wrote results/pa_match_design.json and plot")


if __name__ == "__main__":
    main()
