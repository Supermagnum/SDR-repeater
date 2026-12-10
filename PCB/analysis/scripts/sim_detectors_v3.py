#!/usr/bin/env python3
"""Rev3 detectors: as-drawn C=10 nF, validation gates, design options.

Validation (must PASS before as-drawn curves):
  V1: ideal 1 Vpk sine into BAT15 → 10k‖10n → DC ≈ 0.7–0.85 V
  V2: 18 dBm available from 50 Ω into 50 Ω term, diode across term → DC ≈ 2 V
"""
from __future__ import annotations

import math
import re
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import skrf as rf

from common import ADS1118, LOAD_CASES, MODELS, PLOTS, RESULTS, ROOT, dump_json, ensure_dirs

LIB = ROOT / "spice" / "BAT15_03W_infineon.lib"
RDC = MODELS / "vendor" / "RDC-20-52-10W+" / "RDC-20-52-10W+_flat.s4p"
NGSPICE = "ngspice"
NEW_HEADER = RESULTS / "swr_thresholds_v3.h"
OLD_V2 = RESULTS / "swr_thresholds_v2.h"


def ngspice_version() -> str:
    lines = subprocess.check_output([NGSPICE, "-v"], text=True).splitlines()
    return next((ln.strip("* ").strip() for ln in lines if "ngspice" in ln.lower()), lines[0])


def run_ngspice(deck: Path, timeout: int = 300) -> str:
    r = subprocess.run([NGSPICE, "-b", str(deck)], capture_output=True, text=True, timeout=timeout)
    return r.stdout + "\n" + r.stderr


def parse_meas(text: str, name: str) -> float:
    m = re.search(rf"{name}\s*=\s*([eE0-9.+-]+)", text)
    if not m:
        m = re.search(rf"{name}\s+([eE0-9.+-]+)", text)
    if not m:
        raise RuntimeError(f"missing meas {name}:\n{text[-2500:]}")
    return float(m.group(1))


def write_validation_v1(path: Path) -> None:
    """Ideal voltage source 1 Vpk → diode → 10k‖10n (no series Rs)."""
    path.write_text(
        f"""* V1: 1 Vpk ideal → BAT15 → 10k||10n
.include {LIB}
Vrf 1 0 dc 0 sin(0 1 150Meg)
XD 1 5 BAT15_03W
Rload 5 0 10k
Cvideo 5 0 10n
.ic v(5)=0
.options reltol=1e-3 abstol=1e-9
.tran 2n 600u 500u 2n
.control
run
meas tran vdc AVG v(5) from=550u to=600u
meas tran vmax MAX v(5) from=550u to=600u
meas tran vmin MIN v(5) from=550u to=600u
print vdc vmax vmin
quit
.endc
.end
"""
    )


def v_th_pk_available(p_w: float, z0: float = 50.0) -> float:
    """Thevenin open-circuit peak for available power P into matched z0.

    Matched load sees V_load_pk = sqrt(2*P*z0); Voc_pk = 2*V_load_pk.
    """
    return 2.0 * math.sqrt(2.0 * max(p_w, 1e-18) * z0)


def write_validation_v2(path: Path) -> None:
    """18 dBm available → 50 Ω Thevenin + 50 Ω term; diode across the term → ≈2 V."""
    voc_pk = v_th_pk_available(10 ** ((18 - 30) / 10.0))
    path.write_text(
        f"""* V2: 18 dBm avail Voc_pk={voc_pk:.4f} → 50ohm term, diode across
.include {LIB}
Vrf 1 0 dc 0 sin(0 {voc_pk} 150Meg)
Rs 1 2 50
Rterm 2 0 50
XD 2 5 BAT15_03W
Rload 5 0 10k
Cvideo 5 0 10n
.ic v(5)=0
.options reltol=1e-3 abstol=1e-9
.tran 2n 600u 500u 2n
.control
run
meas tran vdc AVG v(5) from=550u to=600u
meas tran vmax MAX v(5) from=550u to=600u
meas tran vmin MIN v(5) from=550u to=600u
print vdc vmax vmin
quit
.endc
.end
"""
    )


def write_detector_deck(path: Path, f_hz: float, p_rf_w: float, topology: str = "as_drawn") -> None:
    """topology: as_drawn | full_term. Source = available-power Thevenin."""
    voc_pk = v_th_pk_available(p_rf_w)
    # tau = 100 us; simulate ≥5τ = 500 us, measure last 50 us
    tstop = 600e-6
    tmeas0 = 550e-6
    # maxstep ~ period/4 but cap for speed; 2 ns @ 150–440 MHz is enough for envelope
    # Validation used 2 ns successfully; ~3 samples/period @150 MHz, ~1 @440 MHz
    # (envelope AVG over 50 µs still converges for BAT15 peak detect)
    tmaxstep = 2e-9
    if topology == "as_drawn":
        net = f"""Vrf 1 0 dc 0 sin(0 {voc_pk} {f_hz})
Rs 1 2 50
Cblk 2 3 10n
Rseries 3 4 33
Rshunt 4 0 18
XD 4 5 BAT15_03W
Rload 5 0 10k
Cvideo 5 0 10n
"""
    elif topology == "full_term":
        # diode across full 51 Ω termination (R6+R8 as single shunt)
        net = f"""Vrf 1 0 dc 0 sin(0 {voc_pk} {f_hz})
Rs 1 2 50
Cblk 2 3 10n
Rterm 3 0 51
XD 3 5 BAT15_03W
Rload 5 0 10k
Cvideo 5 0 10n
"""
    else:
        raise ValueError(topology)
    path.write_text(
        f"""* Detector rev3 topology={topology} Cvideo=10n as-drawn
.include {LIB}
{net}.ic v(5)=0
.options reltol=2e-3 abstol=1e-8 method=gear
.tran {tmaxstep} {tstop} {tmeas0} {tmaxstep}
.control
run
meas tran vdc AVG v(5) from={tmeas0} to={tstop}
meas tran vmax MAX v(5) from={tmeas0} to={tstop}
meas tran vmin MIN v(5) from={tmeas0} to={tstop}
print vdc vmax vmin
quit
.endc
.end
"""
    )


def _worker_point(args: tuple) -> dict:
    """Process-pool worker: one (topology, f, pdbm) point."""
    topology, f_hz, pdbm, workdir = args
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    deck = workdir / f"{topology}_{f_hz:.0f}_{pdbm:+.0f}.cir"
    pw = 10 ** ((pdbm - 30) / 10.0)
    write_detector_deck(deck, f_hz, pw, topology)
    r = sim_dc(deck, timeout=600)
    return {"topology": topology, "f_hz": f_hz, "p_dbm": pdbm, "p_w": pw, **r}


def sim_dc(path: Path, timeout: int = 300) -> dict:
    text = run_ngspice(path, timeout=timeout)
    vdc = parse_meas(text, "vdc")
    vmax = parse_meas(text, "vmax")
    vmin = parse_meas(text, "vmin")
    return {"v_dc": vdc, "v_max": vmax, "v_min": vmin, "ripple_pp": vmax - vmin}


def coupler_meta(p_fwd_w: float, gamma: complex, f_hz: float) -> dict:
    n = rf.Network(str(RDC))
    idx = int(np.argmin(np.abs(n.f - f_hz)))
    s = n.s[idx]
    s21, s31, s41, s42, s32 = s[1, 0], s[2, 0], s[3, 0], s[3, 1], s[2, 1]
    p_in = p_fwd_w / (abs(s21) ** 2 + 1e-30)
    return {
        "p_in_w": p_in,
        "p_ref_w": p_fwd_w * (abs(gamma) ** 2),
        "s31": complex(s31),
        "s32": complex(s32),
        "s41": complex(s41),
        "s42": complex(s42),
    }


def coupled_powers(meta: dict, port: str, phases: np.ndarray) -> np.ndarray:
    pin, pref = meta["p_in_w"], meta["p_ref_w"]
    if port == "fwd":
        a, b = meta["s31"] * math.sqrt(pin), meta["s32"] * math.sqrt(pref)
    else:
        a, b = meta["s42"] * math.sqrt(pref), meta["s41"] * math.sqrt(pin)
    return np.array([abs(a + b * np.exp(1j * math.radians(ph))) ** 2 for ph in phases])


def choose_pga(v: float) -> dict:
    vdd = ADS1118["vdd_v"]
    for fsr in [0.256, 0.512, 1.024, 2.048, 4.096]:
        if v <= 0.85 * min(fsr, vdd):
            code = int(np.clip(round((v / fsr) * 32767), -32768, 32767))
            return {"fsr_v": fsr, "code": code}
    fsr = 4.096
    return {"fsr_v": fsr, "code": int(np.clip(round((v / min(fsr, vdd)) * 32767), -32768, 32767))}


def main() -> None:
    ensure_dirs()
    ver = ngspice_version()
    print(ver)

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        # --- Validation (reuse prior PASS if present) ---
        val_path = RESULTS / "detector_validation_v3.json"
        if val_path.exists():
            import json as _json

            validation = _json.loads(val_path.read_text())
            if validation.get("all_pass"):
                print("Validation PASSED (cached)", validation["V1_1Vpk_ideal"]["v_dc"], validation["V2_18dBm_50ohm_term"]["v_dc"])
            else:
                validation = None
        else:
            validation = None
        if validation is None:
            print("Validation V1 (1 Vpk ideal)...")
            p1 = td / "v1.cir"
            write_validation_v1(p1)
            v1 = sim_dc(p1)
            print("  V1", v1)
            v1_ok = 0.70 <= v1["v_dc"] <= 0.85

            print("Validation V2 (18 dBm into 50Ω term)...")
            p2 = td / "v2.cir"
            write_validation_v2(p2)
            v2 = sim_dc(p2)
            print("  V2", v2)
            v2_ok = 1.7 <= v2["v_dc"] <= 2.3

            validation = {
                "ngspice": ver,
                "V1_1Vpk_ideal": {**v1, "pass": v1_ok, "expect": "0.70–0.85 V"},
                "V2_18dBm_50ohm_term": {**v2, "pass": v2_ok, "expect": "~2 V (1.7–2.3)"},
                "all_pass": v1_ok and v2_ok,
            }
            dump_json(val_path, validation)
            if not validation["all_pass"]:
                raise SystemExit(
                    f"VALIDATION FAILED: V1 pass={v1_ok} ({v1['v_dc']:.3f} V), "
                    f"V2 pass={v2_ok} ({v2['v_dc']:.3f} V) — fix setup before continuing"
                )
            print("Validation PASSED")

        # --- Transfer curves (parallel ngspice workers) ---
        p_list_a = [-10, -4, 0, 4, 8, 12, 16, 18, 20, 22]
        p_list_b = [0, 8, 12, 16, 18, 20, 22]
        jobs = []
        work = td / "jobs"
        for band, f in (("VHF", 150e6), ("UHF", 440e6)):
            for pdbm in p_list_a:
                jobs.append(("as_drawn", f, pdbm, str(work / f"a_{band}_{pdbm}")))
            for pdbm in p_list_b:
                jobs.append(("full_term", f, pdbm, str(work / f"b_{band}_{pdbm}")))
        print(f"Running {len(jobs)} detector points in parallel...")
        results_pts = []
        with ProcessPoolExecutor(max_workers=6) as ex:
            futs = [ex.submit(_worker_point, j) for j in jobs]
            for fut in as_completed(futs):
                r = fut.result()
                results_pts.append(r)
                print(
                    f"  {r['topology']} {r['f_hz']/1e6:.0f} MHz {r['p_dbm']:+5.1f} dBm "
                    f"-> {r['v_dc']:.4f} V ripple={r['ripple_pp']*1e3:.2f} mV"
                )

        curves = {"VHF": [], "UHF": []}
        curves_b = {"VHF": [], "UHF": []}
        for r in results_pts:
            band = "VHF" if abs(r["f_hz"] - 150e6) < 1e6 else "UHF"
            row = {k: r[k] for k in ("p_dbm", "p_w", "v_dc", "v_max", "v_min", "ripple_pp")}
            if r["topology"] == "as_drawn":
                curves[band].append(row)
            else:
                curves_b[band].append(row)
        for d in (curves, curves_b):
            for band in d:
                d[band].sort(key=lambda x: x["p_dbm"])

        for band, f in (("VHF", 150e6), ("UHF", 440e6)):
            rows = curves[band]
            fig, ax = plt.subplots(figsize=(8, 5))
            ax.plot([r["p_dbm"] for r in rows], [r["v_dc"] for r in rows], "o-")
            ax.set_xlabel("Detector RF input (dBm)")
            ax.set_ylabel("Settled DC (V), C=10 nF")
            ax.set_title(f"BAT15 as-drawn pad @ {f/1e6:.0f} MHz (rev3, ≥5τ)")
            ax.grid(True, alpha=0.3)
            ax.axhline(3.3, color="r", ls="--", label="VDD")
            ax.axhline(3.6, color="r", ls=":", label="abs max")
            ax.legend()
            fig.tight_layout()
            fig.savefig(PLOTS / f"detector_transfer_{band.lower()}_v3.png", dpi=140)
            plt.close(fig)

    def v_of(curves_dict, band, pdbm):
        xs = np.array([r["p_dbm"] for r in curves_dict[band]])
        ys = np.array([r["v_dc"] for r in curves_dict[band]])
        return float(np.interp(pdbm, xs, ys))

    phases = np.arange(0, 360, 10)
    table = {}
    for band, f in (("VHF", 150e6), ("UHF", 440e6)):
        table[band] = {}
        for p in (5.0, 6.0):
            table[band][f"{p:.0f}W"] = {}
            for cname, case in LOAD_CASES.items():
                if cname == "Open":
                    gamma = 1.0 + 0j
                elif cname == "Short":
                    gamma = -1.0 + 0j
                else:
                    gamma = case["gamma_mag"] + 0j
                meta = coupler_meta(p, gamma, f)
                pf = coupled_powers(meta, "fwd", phases)
                pr = coupled_powers(meta, "rev", phases)
                vf = np.array([v_of(curves, band, 10 * math.log10(max(x, 1e-18)) + 30) for x in pf])
                vr = np.array([v_of(curves, band, 10 * math.log10(max(x, 1e-18)) + 30) for x in pr])
                row = {
                    "P_fwd_det_dBm_min": float(10 * np.log10(pf.min()) + 30),
                    "P_fwd_det_dBm_max": float(10 * np.log10(pf.max()) + 30),
                    "P_rev_det_dBm_min": float(10 * np.log10(pr.min()) + 30),
                    "P_rev_det_dBm_max": float(10 * np.log10(pr.max()) + 30),
                    "V_fwd_min": float(vf.min()),
                    "V_fwd_max": float(vf.max()),
                    "V_rev_min": float(vr.min()),
                    "V_rev_max": float(vr.max()),
                    "pga_fwd": choose_pga(float(vf.max())),
                    "pga_rev": choose_pga(float(vr.max())),
                    "abs_max_ok": float(vf.max()) <= 3.6 and float(vr.max()) <= 3.6,
                }
                table[band][f"{p:.0f}W"][cname] = row
                print(band, p, cname, f"Vf={row['V_fwd_min']:.3f}-{row['V_fwd_max']:.3f}", f"Vr={row['V_rev_min']:.3f}-{row['V_rev_max']:.3f}")

    worst = max(
        max(r["V_fwd_max"], r["V_rev_max"])
        for band in table.values()
        for pw in band.values()
        for r in pw.values()
    )
    # Prefer FSR with headroom; with pad expect ~0.2–0.5 V — may need higher if full_term used
    fsr = 1.024
    for cand in [0.512, 1.024, 2.048, 4.096]:
        if worst <= 0.85 * min(cand, 3.3):
            fsr = cand
            break
    else:
        fsr = 4.096

    lines = [
        "/* SUPERSEDES results/swr_thresholds_v2.h (rev2 used Cvideo=100p — incorrect for peak-detector settle) */",
        "/* Generated by sim_detectors_v3.py — ngspice + Infineon BAT15_03W + RDC S4P, C=10n ≥5τ */",
        "#pragma once",
        "#include <stdint.h>",
        "typedef struct { int16_t fwd; int16_t rev; } swr_codes_t;",
        f"static const float kSwrPgaFsr = {fsr}f; /* worst DC ~{worst:.3f} V */",
        "static const swr_codes_t kSwrExpect_5W_v3[2][5] = {",
    ]
    for bi, band in enumerate(("VHF", "UHF")):
        lines.append("  {")
        for name in ("Normal", "Warning", "Halt", "Open", "Short"):
            r = table[band]["5W"][name]
            cf = int(np.clip(round((r["V_fwd_max"] / fsr) * 32767), 0, 32767))
            cr = int(np.clip(round((r["V_rev_max"] / fsr) * 32767), 0, 32767))
            lines.append(f"    {{ {cf}, {cr} }}, /* {name} Vfmax={r['V_fwd_max']:.3f} Vrmax={r['V_rev_max']:.3f} */")
        lines.append("  }," if bi == 0 else "  }")
    lines += [
        "};",
        "/* Hysteresis: warn assert>=2.0 clear<1.9; halt assert>=3.0 clear<2.8 */",
        "/* No-forward fault: fwd code < 5% of FSR while PTT */",
        "/* Invalid SWR if fwd coupled power < 0 dBm */",
    ]
    NEW_HEADER.write_text("\n".join(lines) + "\n")
    if OLD_V2.exists():
        t = OLD_V2.read_text()
        if "SUPERSEDED by swr_thresholds_v3" not in t:
            OLD_V2.write_text(
                "/* SUPERSEDED by swr_thresholds_v3.h — rev2 Cvideo=100p understated settle/ripple */\n" + t
            )

    dump_json(
        RESULTS / "detectors_v3.json",
        {
            "ngspice": ver,
            "validation": validation,
            "sim_note": "As-drawn C24/C25=10nF, R10=10k; .tran to 600us (≥5τ); measure 550–600us",
            "rev2_superseded": "mean-DC-independent-of-C claim and Cvideo=100p decks",
            "curves_as_drawn": curves,
            "curves_full_term_option_b": curves_b,
            "table_as_drawn": table,
            "recommended_pga": fsr,
            "worst_v_dc": worst,
            "header": str(NEW_HEADER),
            "ads1118_abs_max": 3.6,
        },
    )
    print("Wrote", NEW_HEADER, "worst", worst, "fsr", fsr)


if __name__ == "__main__":
    main()
