#!/usr/bin/env python3
"""Rev3: Z at GRF5604 RFOUT; Smith vs 50Ω; physical-source stress (power falls into mismatch).

GRF5604DS (docs/GRF5604DS.pdf):
  - ZRF_OUT = 50 Ω with 5-element match
  - VCC = 5 V typ; OP1dB ≈ 38 dBm on 450–470 MHz EVB tuning set
  - Abs max: Load VSWR ≤ 3.5:1 for PIN rating (input); contact apps for other bands
  - EVB: M14=0908SQ 23 nH, M18≈2.2 nH LQW18, M3=33 pF, M19=27 pF (close to as-drawn)
  - VSHDN TRISE=3300 ns, TFALL=32 ns
"""
from __future__ import annotations

import math

import matplotlib.pyplot as plt
import numpy as np

from common import PLOTS, RESULTS, dump_json, ensure_dirs
from sim_stress_v2 import build_pa_match, build_vhf_sections, rate_part, zl_from_gamma


def atten_abcd(il_db: float) -> np.ndarray:
    k = 10 ** (-il_db / 20)
    return np.array(
        [
            [(1 + k) / (2 * k), 50 * (1 - k) / (2 * k)],
            [(1 - k) / (2 * 50 * k), (1 + k) / (2 * k)],
        ],
        dtype=complex,
    )


def cascade(secs: list) -> np.ndarray:
    a = np.eye(2, dtype=complex)
    for _, m, _ in secs:
        a = a @ m
    return a


def zin_from_abcd(abcd: np.ndarray, zl: complex) -> complex:
    A, B, C, D = abcd[0, 0], abcd[0, 1], abcd[1, 0], abcd[1, 1]
    return (A * zl + B) / (C * zl + D + 1e-30)


def gamma_of_z(z: complex, z0: float = 50.0) -> complex:
    return (z - z0) / (z + z0 + 1e-30)


def build_chain_vhf(w: float) -> list:
    # build_vhf_sections already includes U3/U4 thru + filter + coupler
    return build_pa_match(w) + build_vhf_sections(w)


def smith_plot(gammas_vhf, gammas_uhf, path) -> None:
    fig, ax = plt.subplots(figsize=(7, 7))
    th = np.linspace(0, 2 * np.pi, 400)
    ax.plot(np.cos(th), np.sin(th), "k-", lw=0.8)
    for r in (0.2, 0.5, 1.0, 2.0, 5.0):
        c = r / (1 + r)
        rad = 1 / (1 + r)
        ax.plot(c + rad * np.cos(th), rad * np.sin(th), color="0.7", lw=0.5)
    ax.plot([g.real for g in gammas_vhf], [g.imag for g in gammas_vhf], "b.-", ms=4, label="VHF 130–175 (J1=50)")
    ax.plot([g.real for g in gammas_uhf], [g.imag for g in gammas_uhf], "r.-", ms=4, label="400–480 w/ VHF filter (idle path)")
    ax.plot(0, 0, "g*", ms=14, label="50 Ω target (ZRF_OUT)")
    ax.set_aspect("equal")
    ax.set_xlim(-1.05, 1.05)
    ax.set_ylim(-1.05, 1.05)
    ax.set_xlabel("Γ real")
    ax.set_ylabel("Γ imag")
    ax.set_title("Z at GRF5604 RFOUT looking into as-drawn network")
    ax.legend(loc="upper right", fontsize=8)
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=140)
    plt.close(fig)


def stress_physical_source(f_hz: float, gammas: list, vcc: float = 5.0) -> dict:
    """Voltage-limited Thevenin PA; P into load falls with mismatch (not forced 5 W)."""
    w = 2 * math.pi * f_hz
    secs = build_chain_vhf(w)
    rth = 10.0
    voc_pk = 2.0 * vcc
    voc_rms = voc_pk / math.sqrt(2)

    parts_acc: dict = {}
    p_j1_list = []
    for gamma in gammas:
        zl = zl_from_gamma(gamma)
        abcd = cascade(secs)
        zin = zin_from_abcd(abcd, zl)
        i_in = voc_rms / (rth + zin)
        v = i_in * zin
        i = i_in
        for ref, m, meta in secs:
            try:
                minv = np.linalg.inv(m)
            except np.linalg.LinAlgError:
                continue
            v_out = minv[0, 0] * v + minv[0, 1] * i
            i_out = minv[1, 0] * v + minv[1, 1] * i
            A, B, C, D = m[0, 0], m[0, 1], m[1, 0], m[1, 1]
            if abs(B) >= abs(C) * 50:  # series-dominant
                v_el, i_el = v - v_out, i
            else:
                v_el, i_el = v, i - i_out
            vpk = abs(v_el) * math.sqrt(2)
            irms = abs(i_el)
            prev = parts_acc.get(
                ref,
                {"Vpk_max": 0.0, "Irms_max": 0.0, "kind": meta.get("kind"), "worst_gamma": None, "worst_f": f_hz},
            )
            if vpk > prev["Vpk_max"]:
                prev["Vpk_max"] = float(vpk)
                prev["worst_gamma"] = complex(gamma)
                prev["worst_f"] = f_hz
            if irms > prev["Irms_max"]:
                prev["Irms_max"] = float(irms)
            parts_acc[ref] = prev
            v, i = v_out, i_out
        p_j1_list.append(float(abs(i) ** 2 * max(zl.real, 0.0)))

    return {
        "parts": parts_acc,
        "P_j1_min": float(min(p_j1_list)) if p_j1_list else 0.0,
        "P_j1_max": float(max(p_j1_list)) if p_j1_list else 0.0,
        "P_j1_mean": float(np.mean(p_j1_list)) if p_j1_list else 0.0,
        "model": {"Voc_pk_cap": voc_pk, "Rth_ohm": rth, "Vcc": vcc},
    }


def main() -> None:
    ensure_dirs()
    g_vhf, z_vhf = [], []
    for f_mhz in np.linspace(130, 175, 19):
        w = 2 * math.pi * f_mhz * 1e6
        zin = zin_from_abcd(cascade(build_chain_vhf(w)), 50)
        g = gamma_of_z(zin)
        z_vhf.append({"f_mhz": float(f_mhz), "zin_real": zin.real, "zin_imag": zin.imag, "gamma_mag": abs(g)})
        g_vhf.append(g)
    g_uhf, z_uhf = [], []
    for f_mhz in np.linspace(400, 480, 17):
        w = 2 * math.pi * f_mhz * 1e6
        zin = zin_from_abcd(cascade(build_chain_vhf(w)), 50)
        g = gamma_of_z(zin)
        z_uhf.append({"f_mhz": float(f_mhz), "zin_real": zin.real, "zin_imag": zin.imag, "gamma_mag": abs(g)})
        g_uhf.append(g)

    smith_plot(g_vhf, g_uhf, PLOTS / "pa_load_smith_v3.png")
    min_v, min_u = min(abs(g) for g in g_vhf), min(abs(g) for g in g_uhf)
    if min_v < 0.33 and min_u < 0.33:
        tuned = "both (passable)"
    elif min_v < 0.33:
        tuned = "VHF"
    elif min_u < 0.33:
        tuned = "UHF"
    else:
        tuned = "neither well-matched to 50 Ω (as-drawn VHF filter path)"

    cases = {
        "Normal": [0.091 * np.exp(1j * math.radians(ph)) for ph in range(0, 360, 10)],
        "Warning": [0.333 * np.exp(1j * math.radians(ph)) for ph in range(0, 360, 10)],
        "Halt": [0.5 * np.exp(1j * math.radians(ph)) for ph in range(0, 360, 10)],
        "Open": [1.0 + 0j],
        "Short": [-1.0 + 0j],
        "Full_|Γ|=1": [1.0 * np.exp(1j * math.radians(ph)) for ph in range(0, 360, 10)],
    }
    phys = {}
    for f in (130e6, 150e6, 175e6):
        key = f"{f/1e6:.0f}MHz"
        phys[key] = {}
        for cname, gammas in cases.items():
            st = stress_physical_source(f, gammas)
            rated = {ref: rate_part(ref, data) for ref, data in st["parts"].items()}
            phys[key][cname] = {
                "P_j1": {"min": st["P_j1_min"], "max": st["P_j1_max"], "mean": st["P_j1_mean"]},
                "parts": rated,
                "model": st["model"],
            }
            worst = max(rated.values(), key=lambda x: x.get("Vpk_max", 0))
            print(f"phys {key} {cname}: Pj1_mean={st['P_j1_mean']:.3f}W Vpk={worst.get('Vpk_max', 0):.1f} {worst.get('verdict')}")

    # Flag 0603HP Irms vs trap currents from physical model Normal+Open
    trap_flags = []
    for fkey, cases_d in phys.items():
        for cname in ("Normal", "Open", "Full_|Γ|=1"):
            for ref in ("L5||C16", "L6||C18", "L7||C20"):
                d = cases_d[cname]["parts"].get(ref)
                if not d:
                    continue
                for mpn, irms_rat in (("0603HP-36N", 0.7), ("0603HP-22N", 0.9), ("0603HP-24N", 0.85)):
                    if ref.startswith("L5") and "36" not in mpn:
                        continue
                    if ref.startswith("L6") and "22" not in mpn:
                        continue
                    if ref.startswith("L7") and "24" not in mpn:
                        continue
                    trap_flags.append(
                        {
                            "f": fkey,
                            "case": cname,
                            "ref": ref,
                            "Irms": d["Irms_max"],
                            "candidate": mpn,
                            "Irms_rating": irms_rat,
                            "ok": d["Irms_max"] <= 0.7 * irms_rat,
                        }
                    )

    dump_json(
        RESULTS / "pa_load_stress_v3.json",
        {
            "grf5604": {
                "zrf_out_ohm": 50,
                "vcc_v": 5,
                "op1db_dbm_typ_uhf_evb": 38,
                "vshdn_trise_ns": 3300,
                "vshdn_tfall_ns": 32,
                "load_vswr_absmax_note": "PIN abs-max table: Load VSWR ≤ 3.5:1 (not a published output VSWR survival rating)",
                "source": "docs/GRF5604DS.pdf",
            },
            "zin_vhf_j1_50": z_vhf,
            "zin_uhf_with_vhf_filter_path": z_uhf,
            "tuning_verdict": tuned,
            "gamma_mag_min_vhf": min_v,
            "gamma_mag_min_uhf_wrong_path": min_u,
            "physical_source_stress": phys,
            "forced_5W_upper_bound": "results/stress_v2.json (Rev2) — labelled upper bound only",
            "candidate_0603HP_vs_trap_I": trap_flags,
            "smith_plot": str(PLOTS / "pa_load_smith_v3.png"),
        },
    )
    print("tuning:", tuned)


if __name__ == "__main__":
    main()
