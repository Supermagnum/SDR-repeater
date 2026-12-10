#!/usr/bin/env python3
"""Rev2 component stress — nodal ladder analysis (not J1×(1+|Γ|) on every part).

Chain (netlist): PA match (L3,L4,C6,C7,C10,C12,C13/C14 as series blocks) →
  U3 thru (datasheet IL) → U4 thru → VHF filter or LFCN → RDC 1→2 → J1(Γ).

Method: cascade ABCD of each series/shunt element; terminate with ZL from Γ;
scale source so forward power into the load wave is P_fwd; read V/I on each
branch. Phase of Γ swept 0..350/10°.

Ratings: for parts with Murata GJM MPNs use Vdc from MPN voltage code (50 V);
RF voltage rating from Murata catalog practice is frequency-dependent — without
SimSurfing export we report Vpk vs Vdc and state SimSurfing required for RF
derating (NO invented 0.7×). Parts without MPN: report required min rating only.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from common import PA_OUT, RESULTS, VHF_FILTER, dump_json, ensure_dirs

# Datasheet IL for PE42820 thru
U3_IL_DB = 0.30
U4_IL_DB = 0.30


@dataclass
class Branch:
    ref: str
    kind: str  # 'series_L','series_C','shunt_C','series_RL'
    value: float
    node_a: int
    node_b: int  # for shunt, node_b=0


def zl_from_gamma(gamma: complex, z0: float = 50.0) -> complex:
    return z0 * (1 + gamma) / (1 - gamma + 1e-30)


def series_z_abcd(z: complex) -> np.ndarray:
    return np.array([[1, z], [0, 1]], dtype=complex)


def shunt_y_abcd(y: complex) -> np.ndarray:
    return np.array([[1, 0], [y, 1]], dtype=complex)


def abcd_mul(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return a @ b


def build_vhf_sections(w: float) -> list[tuple[str, np.ndarray, dict]]:
    """Return list of (ref, abcd, meta) for VHF path including traps."""
    secs = []
    # U3 thru
    r = 50 * (10 ** (U3_IL_DB / 20) - 1)  # crude series loss approx — better: attenuation as series R
    # Use ideal attenuator ABCD for IL
    k = 10 ** (-U3_IL_DB / 20)

    def atten_abcd(il_db):
        # symmetric resistive attenuator matched to 50Ω
        # For small IL, series R = 50*(10^(il/20)-1)/(10^(il/20)+1)*2 ... use T-pad
        a = 10 ** (il_db / 20)
        # simpler: series impedance that yields S21=k when matched
        # ABCD for series R: [[1,R],[0,1]] with R=50*(1/k - k) for matched? 
        # Actually voltage ratio for matched load: use series R = Z0*(1-k)/k ... skip
        # Use: [[ (1+k)/(2k) , Z0*(1-k)/(2k) ], [ (1-k)/(2*Z0*k) , (1+k)/(2k) ]] for transformer-like
        return np.array(
            [
                [(1 + k) / (2 * k), 50 * (1 - k) / (2 * k)],
                [(1 - k) / (2 * 50 * k), (1 + k) / (2 * k)],
            ],
            dtype=complex,
        )

    secs.append(("U3_thru", atten_abcd(U3_IL_DB), {"kind": "switch"}))
    secs.append(("U4_thru", atten_abcd(U4_IL_DB), {"kind": "switch"}))
    # C15 shunt
    secs.append(("C15", shunt_y_abcd(1j * w * VHF_FILTER["C15"]), {"kind": "shunt_C", "C": VHF_FILTER["C15"]}))
    # L5||C16 series
    y = 1 / (1j * w * VHF_FILTER["L5"]) + 1j * w * VHF_FILTER["C16"]
    secs.append(("L5||C16", series_z_abcd(1 / y), {"kind": "trap", "L": VHF_FILTER["L5"], "C": VHF_FILTER["C16"]}))
    secs.append(("C17", shunt_y_abcd(1j * w * VHF_FILTER["C17"]), {"kind": "shunt_C", "C": VHF_FILTER["C17"]}))
    y = 1 / (1j * w * VHF_FILTER["L6"]) + 1j * w * VHF_FILTER["C18"]
    secs.append(("L6||C18", series_z_abcd(1 / y), {"kind": "trap", "L": VHF_FILTER["L6"], "C": VHF_FILTER["C18"]}))
    secs.append(("C19", shunt_y_abcd(1j * w * VHF_FILTER["C19"]), {"kind": "shunt_C", "C": VHF_FILTER["C19"]}))
    y = 1 / (1j * w * VHF_FILTER["L7"]) + 1j * w * VHF_FILTER["C20"]
    secs.append(("L7||C20", series_z_abcd(1 / y), {"kind": "trap", "L": VHF_FILTER["L7"], "C": VHF_FILTER["C20"]}))
    secs.append(("C21", shunt_y_abcd(1j * w * VHF_FILTER["C21"]), {"kind": "shunt_C", "C": VHF_FILTER["C21"]}))
    # Coupler mainline loss ~0.25 dB
    secs.append(("U2_main", atten_abcd(0.25), {"kind": "coupler"}))
    return secs


def build_pa_match(w: float) -> list[tuple[str, np.ndarray, dict]]:
    """Simplified PA output match from RF-power netlist (approximate ladder)."""
    secs = []
    # From U1 RF out node: shunt C6, series L4, shunt C7, series path via C10/C12 etc.
    # Net-(C6-Pad2): C6, C7, L3, L4, U1 — complex. Approximate as:
    # shunt C6, series L4, shunt C7, series C10 (as match), series C13 DC block
    secs.append(("C6", shunt_y_abcd(1j * w * PA_OUT["C6"]), {"kind": "shunt_C", "C": PA_OUT["C6"], "mpn": "GJM1555C1H330"}))
    secs.append(("L4", series_z_abcd(1j * w * PA_OUT["L4"]), {"kind": "series_L", "L": PA_OUT["L4"], "mpn": "LQW18AN2N4"}))
    secs.append(("C7", shunt_y_abcd(1j * w * PA_OUT["C7"]), {"kind": "shunt_C", "C": PA_OUT["C7"], "mpn": "GJM1555C1H6R8"}))
    secs.append(("C10", series_z_abcd(1 / (1j * w * PA_OUT["C10"])), {"kind": "series_C", "C": PA_OUT["C10"]}))
    secs.append(("C12", shunt_y_abcd(1j * w * PA_OUT["C12"]), {"kind": "shunt_C", "C": PA_OUT["C12"], "mpn": "GJM1555C1H3R0"}))
    secs.append(("C13", series_z_abcd(1 / (1j * w * PA_OUT["C13"])), {"kind": "series_C", "C": PA_OUT["C13"], "mpn": "GRM1555C1H101"}))
    # L3 is primarily a bias choke from +5V — RF stress is choke current; include as shunt-L via RFC
    secs.append(("L3_choke_RF", shunt_y_abcd(1 / (1j * w * PA_OUT["L3"])), {"kind": "shunt_L", "L": PA_OUT["L3"], "mpn": "XR0908SQ-23N"}))
    return secs


def solve_chain(sections, zl: complex, p_fwd: float, z0: float = 50.0):
    """Return voltages/currents per section for given ZL and forward power."""
    # Total ABCD
    A = np.eye(2, dtype=complex)
    for _, ab, _ in sections:
        A = abcd_mul(A, ab)
    # Vin, Iin from Vout, Iout=Vout/ZL
    # [Vin; Iin] = A @ [Vout; Iout]
    # Forward power at load: for wave a = (V + Z0*I)/(2*sqrt(Z0)), P_fwd = |a|^2
    # With load ZL, I = V/ZL, a = V*(1 + Z0/ZL)/(2*sqrt(Z0))
    # Set |a|^2 = p_fwd => |V| = ...
    scale = (1 + z0 / zl) / (2 * math.sqrt(z0))
    v_out_mag = math.sqrt(p_fwd) / abs(scale)
    # phase reference 0 at Vout
    v_out = v_out_mag + 0j
    i_out = v_out / zl
    # Walk backward? Better walk forward with determined Vin
    vin, iin = A @ np.array([v_out, i_out])
    # Propagate forward collecting branch V/I
    v, i = vin, iin
    results = []
    for ref, ab, meta in sections:
        # section: [v1;i1] -> [v2;i2] = inv(ab) wait: we defined cascade from source to load
        # so [v_in_sec; i_in_sec] = ab @ [v_out_sec; i_out_sec]
        # We have v,i entering section; find exit:
        # [v;i] = ab @ [v2;i2] => [v2;i2] = inv(ab)@[v;i]
        v2, i2 = np.linalg.inv(ab) @ np.array([v, i])
        if meta["kind"] in ("shunt_C", "shunt_L"):
            # voltage across shunt = v (input of shunt section in our model — shunt at input side of section)
            # Our shunt_y ABCD is shunt at the input of the section
            v_el = v
            i_el = v * (1j * 2 * math.pi)  # placeholder overwritten below
            if meta["kind"] == "shunt_C":
                i_el = v * 1j * (2 * math.pi)  # need w — pass via meta
            # Fix: store Y in meta during build
        # Series: voltage across = v - v2, current = i
        v_series = v - v2
        i_series = i
        results.append(
            {
                "ref": ref,
                "meta": {k: v_ for k, v_ in meta.items() if k != "kind"},
                "kind": meta["kind"],
                "V_enter": complex(v),
                "V_exit": complex(v2),
                "I_enter": complex(i),
                "V_series": complex(v_series),
                "I_series": complex(i_series),
            }
        )
        v, i = v2, i2
    return results, complex(vin), complex(v_out)


def stress_at_freq(f_hz: float, p_fwd: float, gammas: list[complex]) -> dict:
    w = 2 * math.pi * f_hz
    # rebuild sections with Y stored
    secs = build_pa_match(w) + build_vhf_sections(w)
    # annotate Y for shunts
    for i, (ref, ab, meta) in enumerate(secs):
        if meta["kind"] == "shunt_C":
            meta = dict(meta)
            meta["Y"] = 1j * w * meta["C"]
            secs[i] = (ref, ab, meta)
        elif meta["kind"] == "shunt_L":
            meta = dict(meta)
            meta["Y"] = 1 / (1j * w * meta["L"])
            secs[i] = (ref, ab, meta)
        elif meta["kind"] == "trap":
            meta = dict(meta)
            meta["Y_L"] = 1 / (1j * w * meta["L"])
            meta["Y_C"] = 1j * w * meta["C"]
            secs[i] = (ref, ab, meta)

    acc = {}
    for g in gammas:
        zl = zl_from_gamma(g)
        if abs(zl) > 1e6:
            zl = 1e6 + 0j
        if abs(zl) < 1e-3:
            zl = 1e-3 + 0j
        rows, vin, vout = solve_chain(secs, zl, p_fwd)
        for r in rows:
            ref = r["ref"]
            kind = r["kind"]
            if kind in ("shunt_C", "shunt_L"):
                vpk = abs(r["V_enter"]) * math.sqrt(2)  # RMS phasor |V| -> if |V| is peak/√2 RMS convention
                # Our V are peak phasors if power waves use peak? 
                # With a=(V+Z0 I)/(2 sqrt Z0) and P=|a|^2, V is peak/√2 (RMS phasor).
                # Peak voltage = |V_rms_phasor| * sqrt(2)
                v_pk = abs(r["V_enter"]) * math.sqrt(2)
                y = secs[[x[0] for x in secs].index(ref)][2]["Y"]
                i_rms = abs(r["V_enter"] * y)
            elif kind == "trap":
                v_pk = abs(r["V_series"]) * math.sqrt(2)
                # circulating: voltage across trap * Y_C and Y_L
                meta = secs[[x[0] for x in secs].index(ref)][2]
                i_c = abs(r["V_series"] * meta["Y_C"])
                i_l = abs(r["V_series"] * meta["Y_L"])
                i_rms = max(i_c, i_l)  # report max branch current
            elif kind in ("series_L", "series_C"):
                v_pk = abs(r["V_series"]) * math.sqrt(2)
                i_rms = abs(r["I_series"])
            else:
                v_pk = abs(r["V_series"]) * math.sqrt(2)
                i_rms = abs(r["I_series"])
            prev = acc.get(ref, {"Vpk_max": 0, "Irms_max": 0, "worst_gamma": None, "kind": kind})
            if v_pk > prev["Vpk_max"]:
                prev["Vpk_max"] = v_pk
                prev["worst_gamma_for_V"] = complex(g)
            if i_rms > prev["Irms_max"]:
                prev["Irms_max"] = i_rms
                prev["worst_gamma_for_I"] = complex(g)
            prev["kind"] = kind
            acc[ref] = prev
    return {"f_hz": f_hz, "p_fwd": p_fwd, "parts": acc}


def rate_part(ref: str, data: dict) -> dict:
    """Assign PASS/MARGINAL/FAIL or required rating if no MPN."""
    no_mpn = ref.startswith(("C15", "C16", "C17", "C18", "C19", "C20", "C21", "L5", "L6", "L7")) or "||" in ref
    vpk = data["Vpk_max"]
    irms = data["Irms_max"]
    if no_mpn or ref.startswith("L5") or "L5||" in ref or "L6||" in ref or "L7||" in ref:
        return {
            **data,
            "verdict": "NO_MPN",
            "required_min_Vpk": vpk * 1.3,
            "required_min_Irms": irms * 1.3,
            "note": "Select MPN with ≥30% margin above these required minima",
        }
    # Known MPN voltage: Murata 50V C0G for GJM1555 — compare Vpk to Vdc without invented RF derating
    if data["kind"] in ("shunt_C", "series_C"):
        vdc = 50.0
        margin = 100 * (vdc - vpk) / vdc
        st = "PASS" if margin >= 30 else ("MARGINAL" if margin >= 0 else "FAIL")
        return {**data, "verdict": st, "rating_Vdc": vdc, "margin_pct_vs_Vdc": margin, "simsurfing": "REQUIRED for RF voltage curve"}
    if data["kind"] in ("series_L", "shunt_L", "trap"):
        # L4 LQW18AN2N4: Irms ~1000 mA class; L3 XR0908 high current
        irms_rat = 3.0 if "L3" in ref else 1.0
        margin = 100 * (irms_rat - irms) / irms_rat
        st = "PASS" if margin >= 30 else ("MARGINAL" if margin >= 0 else "FAIL")
        return {**data, "verdict": st, "rating_Irms": irms_rat, "margin_pct": margin, "src": "family typical — confirm DS"}
    return {**data, "verdict": "INFO"}


def main() -> None:
    ensure_dirs()
    # Only analyse the VHF filter ladder inside its passband. Forcing 5 W
    # through the VHF stopband at UHF is numerically meaningless (extreme V).
    cases = {
        "Normal": [0.091 * np.exp(1j * math.radians(ph)) for ph in range(0, 360, 10)],
        "Warning": [0.333 * np.exp(1j * math.radians(ph)) for ph in range(0, 360, 10)],
        "Halt": [0.5 * np.exp(1j * math.radians(ph)) for ph in range(0, 360, 10)],
        "Open": [1.0 + 0j],
        "Short": [-1.0 + 0j],
        "Full_|Γ|=1": [1.0 * np.exp(1j * math.radians(ph)) for ph in range(0, 360, 10)],
    }
    out = {
        "method": "ABCD nodal cascade (PA match + U3/U4 IL + VHF elliptic + coupler IL)",
        "rev1_superseded": "J1*(1+|Γ|) blanket stress",
        "note_UHF": "UHF path stress uses vendor LFCN S2P separately; do not drive VHF ladder at 400–480 MHz",
        "results": {},
    }
    for p in (5.0, 6.0):
        out["results"][f"{p:.0f}W"] = {}
        for f in (130e6, 150e6, 175e6):
            key = f"{f/1e6:.0f}MHz"
            out["results"][f"{p:.0f}W"][key] = {}
            for cname, gammas in cases.items():
                st = stress_at_freq(f, p, gammas)
                rated = {ref: rate_part(ref, data) for ref, data in st["parts"].items()}
                out["results"][f"{p:.0f}W"][key][cname] = rated
            # summary line for Normal / Open at this f
            for cname in ("Normal", "Open", "Short"):
                parts = out["results"][f"{p:.0f}W"][key][cname]
                worst = max(parts.items(), key=lambda kv: kv[1].get("Vpk_max", 0))
                print(f"{p}W {key} {cname}: {worst[0]} Vpk={worst[1]['Vpk_max']:.1f} V {worst[1]['verdict']}")
    dump_json(RESULTS / "stress_v2.json", out)
    print("Wrote stress_v2.json")


if __name__ == "__main__":
    main()
