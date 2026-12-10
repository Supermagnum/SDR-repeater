#!/usr/bin/env python3
"""Build Touchstone models from datasheet tables (vendor .s2p download blocked/403).

Sources:
- LFCN-490+: Mini-Circuits datasheet REV.N / LFCN-490+_VIEW.pdf performance table
- RDC-20-52-10W+: Mini-Circuits datasheet REV.A typical performance table
- PE42820: idealized SPDT from datasheet IL/isolation (docs/pe42820ds.pdf)
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import skrf as rf

from common import COUPLER, LFCN490_TABLE, MODELS, PE42820, ensure_dirs, dump_json


def _interp_db(freq_hz: np.ndarray, table_mhz_db: list[tuple[float, float]]) -> np.ndarray:
    xs = np.array([t[0] * 1e6 for t in table_mhz_db], dtype=float)
    ys = np.array([t[1] for t in table_mhz_db], dtype=float)
    # clamp outside range to edge values
    return np.interp(freq_hz, xs, ys, left=ys[0], right=ys[-1])


def build_lfcn490(freq: rf.Frequency) -> rf.Network:
    """Approximate reciprocal 2-port LPF from measured IL table; S11 from crude VSWR~1.2 passband."""
    f = freq.f
    il_db = _interp_db(f, LFCN490_TABLE)
    s21 = 10 ** (-il_db / 20.0)
    # Passband RL ~28 dB typ near 490 from VIEW; stopband poor match — use smooth fade
    rl_db = np.where(f <= 490e6, 28.0, np.clip(40.0 - (f / 1e9) * 10, 5.0, 40.0))
    s11 = 10 ** (-rl_db / 20.0)
    # Force passivity-ish: |S11|^2 + |S21|^2 <= 1
    s11 = np.minimum(s11, np.sqrt(np.maximum(1e-12, 1.0 - s21**2)))
    s = np.zeros((len(f), 2, 2), dtype=complex)
    # Zero phase model (assumption — no phase data in PDF table)
    s[:, 0, 0] = s11
    s[:, 1, 1] = s11
    s[:, 0, 1] = s21
    s[:, 1, 0] = s21
    n = rf.Network(frequency=freq, s=s, z0=50, name="LFCN-490+_from_datasheet_IL")
    n.write_touchstone(str(MODELS / "LFCN-490+_datasheet_approx"))
    return n


def build_coupler_thru(freq: rf.Frequency) -> rf.Network:
    """2-port approximation of coupler mainline (ports Input-Output)."""
    loss = 10 ** (-COUPLER["mainline_loss_db"] / 20.0)
    s11 = 10 ** (-28.0 / 20.0)  # typ RL from DS table ~28-33 dB
    s = np.zeros((len(freq.f), 2, 2), dtype=complex)
    s[:, 0, 0] = s11
    s[:, 1, 1] = s11
    s[:, 0, 1] = loss
    s[:, 1, 0] = loss
    n = rf.Network(frequency=freq, s=s, z0=50, name="RDC_mainline")
    n.write_touchstone(str(MODELS / "RDC-20-52-10W+_mainline_approx"))
    return n


def build_spdt(freq: rf.Frequency, state: str = "RF1") -> rf.Network:
    """3-port SPDT approx: ports 0=RFC, 1=RF1, 2=RF2.

    state='RF1' connects RFC-RF1 with IL, isolates RF2.
    """
    il = 10 ** (-PE42820["il_db_typ"] / 20.0)
    iso = 10 ** (-PE42820["isolation_rfc_rfx_db_min"] / 20.0)
    nfreq = len(freq.f)
    s = np.zeros((nfreq, 3, 3), dtype=complex)
    # crude matched thru + isolation
    if state.upper() == "RF1":
        s[:, 0, 1] = il
        s[:, 1, 0] = il
        s[:, 0, 2] = iso
        s[:, 2, 0] = iso
        s[:, 1, 2] = iso
        s[:, 2, 1] = iso
    else:
        s[:, 0, 2] = il
        s[:, 2, 0] = il
        s[:, 0, 1] = iso
        s[:, 1, 0] = iso
        s[:, 1, 2] = iso
        s[:, 2, 1] = iso
    # weak match
    s[:, 0, 0] = 0.05
    s[:, 1, 1] = 0.05
    s[:, 2, 2] = 0.05
    n = rf.Network(frequency=freq, s=s, z0=50, name=f"PE42820_{state}")
    n.write_touchstone(str(MODELS / f"PE42820_{state}_approx"))
    return n


def main() -> None:
    ensure_dirs()
    freq = rf.Frequency(start=10, stop=2000, npoints=1991, unit="MHz")
    lfcn = build_lfcn490(freq)
    coup = build_coupler_thru(freq)
    sw1 = build_spdt(freq, "RF1")
    sw2 = build_spdt(freq, "RF2")
    meta = {
        "note": "Official Mini-Circuits .s2p ZIP returned HTTP 403 from this host; models rebuilt from datasheet tables.",
        "lfcn_points": len(LFCN490_TABLE),
        "files": [
            "LFCN-490+_datasheet_approx.s2p",
            "RDC-20-52-10W+_mainline_approx.s2p",
            "PE42820_RF1_approx.s3p",
            "PE42820_RF2_approx.s3p",
        ],
        "phase": "zero-phase assumption for LFCN/RDC table models",
    }
    dump_json(MODELS / "model_meta.json", meta)
    print("Wrote models to", MODELS)
    print("LFCN S21@150MHz dB", float(20 * np.log10(abs(lfcn.s[freq.f.searchsorted(150e6), 1, 0]))))
    print("LFCN S21@900MHz dB", float(20 * np.log10(abs(lfcn.s[freq.f.searchsorted(900e6), 1, 0]))))
    _ = (coup, sw1, sw2)


if __name__ == "__main__":
    main()
