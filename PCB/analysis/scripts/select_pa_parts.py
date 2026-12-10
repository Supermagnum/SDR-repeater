#!/usr/bin/env python3
"""Digi-Key (+ jlcsearch) part selection for PA match + VHF filter.

Uses partsfinder DigiKeyClient / JlcSearchClient (OAuth, cache). Parses Digi-Key
v4 ParameterText/ValueText locally — partsfinder _param_map expects legacy keys.
Inductors: Digi-Key Product Information API v4 via DigiKeyClient._search.
"""
from __future__ import annotations

import csv
import json
import math
import re
import time
from pathlib import Path
from typing import Any

import requests

from common import RESULTS, ROOT, dump_json, ensure_dirs

import sys

sys.path.insert(0, str(Path.home() / ".local/share/kicad/10.0/3rdparty/plugins/com_github_Supermagnum_partsfinder"))

from partsfinder.cache import ResponseCache  # noqa: E402
from partsfinder.config import load_config  # noqa: E402
from partsfinder.models import CapacitorQuery  # noqa: E402
from partsfinder.sources.digikey import DigiKeyClient  # noqa: E402
from partsfinder.sources.jlcsearch import JlcSearchClient  # noqa: E402
from partsfinder.values import format_capacitance  # noqa: E402

VENDOR = ROOT / "models" / "vendor"
RATE = 0.3

# Murata Chip Multilayer Ceramic Capacitors catalog (general): for rated Vr ≤ 100 V,
# dielectric withstand (DWV) test is typically 2.5×Vr for 1–5 s; for Vr > 100 V, 1.5×Vr.
# Cite: Murata Cat. No. C02E (Chip Multilayer Ceramic Capacitors) / GQM/GJM series specs.
MURATA_DWV_NOTE = (
    "Murata C02E / GQM·GJM: DWV test 2.5×Vr (Vr≤100V) or 1.5×Vr (Vr>100V), 1–5 s"
)


def param_map_v4(product: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in product.get("Parameters") or []:
        name = p.get("ParameterText") or p.get("Parameter") or ""
        value = p.get("ValueText") or p.get("Value") or ""
        if name:
            out[str(name)] = str(value)
    return out


def dk_pn(product: dict[str, Any]) -> str | None:
    vars_ = product.get("ProductVariations") or []
    cut = [v for v in vars_ if "Cut" in str((v.get("PackageType") or {}).get("Name", ""))]
    for v in cut or vars_:
        pn = v.get("DigiKeyProductNumber")
        if pn:
            return str(pn)
    return None


def parse_voltage(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*V", text, re.I)
    return float(m.group(1)) if m else None


def parse_current_a(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*mA", text, re.I)
    if m:
        return float(m.group(1)) * 1e-3
    m = re.search(r"(\d+(?:\.\d+)?)\s*A", text, re.I)
    return float(m.group(1)) if m else None


def parse_L(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(nH|uH|µH|mH|H)", text, re.I)
    if not m:
        return None
    v = float(m.group(1))
    u = m.group(2).lower().replace("µ", "u")
    return v * {"nh": 1e-9, "uh": 1e-6, "mh": 1e-3, "h": 1.0}[u]


def parse_freq(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(GHz|MHz|kHz|Hz)", text, re.I)
    if not m:
        return None
    v = float(m.group(1))
    return v * {"ghz": 1e9, "mhz": 1e6, "khz": 1e3, "hz": 1.0}[m.group(2).lower()]


def parse_tol_pct(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
    return float(m.group(1)) if m else None


def pkg_of(text: str | None) -> str:
    if not text:
        return ""
    m = re.search(r"(0201|0402|0603|0805|1206|1210|0505|1111)", text)
    return m.group(1) if m else text.split()[0]


def active(product: dict[str, Any]) -> bool:
    if product.get("Discontinued") or product.get("EndOfLife"):
        return False
    st = product.get("ProductStatus") or {}
    s = (st.get("Status") if isinstance(st, dict) else str(st or "")).lower()
    return "obsolete" not in s and "nrnd" not in s


def desc_of(product: dict[str, Any]) -> str:
    d = product.get("Description") or {}
    if isinstance(d, dict):
        return str(d.get("ProductDescription") or d.get("DetailedDescription") or "")
    return str(d)


def normalize_cap(product: dict[str, Any]) -> dict[str, Any] | None:
    pm = param_map_v4(product)
    desc = desc_of(product)
    cap_raw = pm.get("Capacitance")
    if not cap_raw:
        return None
    m = re.search(r"([\d.]+)\s*(pF|nF|uF|µF|F)", cap_raw, re.I)
    if not m:
        return None
    v = float(m.group(1))
    u = m.group(2).lower().replace("µ", "u")
    cap = v * {"pf": 1e-12, "nf": 1e-9, "uf": 1e-6, "f": 1.0}[u]
    series = ""
    if isinstance(product.get("Series"), dict):
        series = str(product["Series"].get("Name") or "")
    mfr = ""
    if isinstance(product.get("Manufacturer"), dict):
        mfr = str(product["Manufacturer"].get("Name") or "")
    mpn = str(product.get("ManufacturerProductNumber") or "")
    diel = pm.get("Temperature Coefficient") or ""
    t = f"{mpn} {series} {desc} {diel}".upper()
    is_c0g = "C0G" in t or "NP0" in t or "PORCELAIN" in t or mpn.upper().startswith(("100A", "100B", "100C"))
    is_rf = any(k in t for k in ("GJM", "GQM", "ATC", "100A", "100B", "600S", "600L", "HIGH Q", "HIGH-Q", "ULTRA-LOW ESR", "PORCELAIN"))
    return {
        "mpn": mpn,
        "manufacturer": mfr,
        "value_F": cap,
        "voltage": parse_voltage(pm.get("Voltage - Rated")),
        "dielectric": diel,
        "package": pkg_of(pm.get("Package / Case") or pm.get("Case Code (Imperial)") or desc),
        "stock": int(product.get("QuantityAvailable") or 0),
        "digikey_pn": dk_pn(product),
        "datasheet": product.get("DatasheetUrl"),
        "series": series,
        "description": desc,
        "active": active(product),
        "is_c0g": is_c0g,
        "is_rf": is_rf,
    }


def normalize_ind(product: dict[str, Any]) -> dict[str, Any] | None:
    pm = param_map_v4(product)
    desc = desc_of(product)
    L = parse_L(pm.get("Inductance"))
    if L is None:
        return None
    irms = None
    for k, v in pm.items():
        if "current" in k.lower() and "sat" not in k.lower() and "inc" not in k.lower():
            irms = parse_current_a(v)
            if irms is not None:
                break
    srf = parse_freq(pm.get("Frequency - Self Resonant") or pm.get("Self Resonant Frequency"))
    q = qf = None
    qt = pm.get("Q @ Freq") or pm.get("Q @ Frequency")
    if qt:
        mq = re.search(r"([\d.]+)\s*@\s*([\d.]+)\s*(MHz|GHz)", qt, re.I)
        if mq:
            q = float(mq.group(1))
            qf = float(mq.group(2)) * (1e9 if mq.group(3).lower() == "ghz" else 1e6)
    series = ""
    if isinstance(product.get("Series"), dict):
        series = str(product["Series"].get("Name") or "")
    mfr = ""
    if isinstance(product.get("Manufacturer"), dict):
        mfr = str(product["Manufacturer"].get("Name") or "")
    mpn = str(product.get("ManufacturerProductNumber") or "")
    return {
        "mpn": mpn,
        "manufacturer": mfr,
        "value_H": L,
        "irms": irms,
        "srf_Hz": srf,
        "Q": q,
        "Q_freq_Hz": qf,
        "tol_pct": parse_tol_pct(pm.get("Tolerance")),
        "package": pkg_of(pm.get("Package / Case") or pm.get("Supplier Device Package") or desc),
        "stock": int(product.get("QuantityAvailable") or 0),
        "digikey_pn": dk_pn(product),
        "datasheet": product.get("DatasheetUrl"),
        "series": series,
        "description": desc,
        "active": active(product),
    }


def dk_search(dk: DigiKeyClient, kw: str, limit: int = 15) -> list[dict]:
    time.sleep(RATE)
    try:
        return dk._search(kw, limit=limit)
    except Exception as e:
        print(f"  search fail '{kw}': {e}")
        return []


def murata_dwv(Vr: float) -> float:
    return 2.5 * Vr if Vr <= 100 else 1.5 * Vr


def irms_est_cap(pkg: str, series: str, mpn: str = "") -> float:
    """Conservative RF current proxy (A) near 150–450 MHz; confirm SimSurfing/ATC."""
    s = f"{series} {mpn}".upper()
    if "100B" in s:
        return 5.0
    if "100A" in s:
        return 3.5
    if "600S" in s:
        return 2.5
    if "GQM22" in s:
        return 4.0
    if "GQM" in s:
        return {"0402": 0.8, "0603": 1.5, "0805": 2.5, "1206": 3.5, "1111": 4.0}.get(pkg, 1.0)
    if "GJM" in s:
        return {"0402": 0.5, "0603": 1.0, "0805": 1.8}.get(pkg, 0.8)
    return {"0402": 0.3, "0603": 0.7, "0805": 1.2, "1206": 2.0}.get(pkg, 0.5)


def lcsc_for_mpn(jlc: JlcSearchClient, mpn: str, C_F: float | None) -> str | None:
    if C_F is None:
        return None
    try:
        q = CapacitorQuery(
            capacitance_farads=C_F,
            min_voltage=16,
            package_min="0402",
            ceramic_only=True,
            rf_high_q=False,
            hide_out_of_stock=True,
        )
        for m in jlc.search_capacitors(q):
            if m.mpn and (m.mpn in mpn or mpn in m.mpn or m.mpn.replace("D", "") in mpn):
                return m.distributor_pn
            # strip tape suffix
            base = re.sub(r"[DR]$", "", mpn)
            if m.mpn and base in m.mpn:
                return m.distributor_pn
    except Exception:
        pass
    return None


def try_sparam(mpn: str, manufacturer: str, datasheet: str | None) -> str | None:
    VENDOR.mkdir(parents=True, exist_ok=True)
    dest = VENDOR / re.sub(r"[^A-Za-z0-9._+-]+", "_", mpn)
    dest.mkdir(parents=True, exist_ok=True)
    note = dest / "DOWNLOAD_NOTE.txt"
    if mpn.upper().startswith(("GJM", "GQM")):
        note.write_text(
            f"Murata {mpn}: export Touchstone from SimSurfing (no unattended public URL).\n"
            f"Datasheet: {datasheet or 'n/a'}\n"
        )
        return None
    if "coilcraft" in (manufacturer or "").lower() or re.match(r"0\d{3}(DC|CS|HP|HQ)-", mpn, re.I):
        # try a few public patterns; usually fail → note
        for url in (
            f"https://www.coilcraft.com/getmedia/{mpn}.s2p",
            f"https://www.coilcraft.com/media/models/{mpn}.s2p",
        ):
            try:
                time.sleep(RATE)
                r = requests.get(url, timeout=15)
                if r.status_code == 200 and len(r.content) > 200 and b"S" in r.content[:500]:
                    path = dest / f"{mpn}.s2p"
                    path.write_bytes(r.content)
                    return str(path)
            except Exception:
                pass
        note.write_text(
            f"Coilcraft {mpn}: download S2P from Coilcraft Model Library / product page.\n"
            f"Datasheet: {datasheet or 'n/a'}\n"
        )
        return None
    if mpn.startswith("100"):
        note.write_text(
            f"ATC/Kyocera {mpn}: request S-parameters from vendor product page.\nDatasheet: {datasheet or 'n/a'}\n"
        )
    return None


# ---------------------------------------------------------------------------
# Curated shopping list (Design B + VHF filter)
# ---------------------------------------------------------------------------

# Each entry: ref, function, value, kind, C_pF/L_nH, band_MHz, Q_assumed, search keywords
SHOP = [
    # VHF match
    {"ref": "MVHF_Lfeed", "function": "VCC choke / match", "value": "100 nH", "kind": "L", "L_nH": 100, "band_MHz": 150, "Q": 40, "kw": ["0603CS-R10XGRW", "100nH inductor Coilcraft 0603"]},
    {"ref": "MVHF_C1", "function": "VHF match shunt", "value": "180 pF", "kind": "C", "C_pF": 180, "band_MHz": 150, "kw": ["GQM2195C2A181JB12D", "GQM 180pF 0805 C0G"]},
    {"ref": "MVHF_L1", "function": "VHF match series", "value": "4.7 nH", "kind": "L", "L_nH": 4.7, "band_MHz": 150, "Q": 60, "kw": ["0402DC-4N7XGRW", "4.7nH inductor Coilcraft"]},
    {"ref": "MVHF_C2", "function": "VHF match shunt", "value": "180 pF", "kind": "C", "C_pF": 180, "band_MHz": 150, "kw": ["GQM2195C2A181JB12D", "GQM 180pF 100V"]},
    {"ref": "MVHF_L2", "function": "VHF match series", "value": "33 nH", "kind": "L", "L_nH": 33, "band_MHz": 150, "Q": 50, "kw": ["0603DC-33NXGRW", "33nH Coilcraft 0603DC"]},
    {"ref": "MVHF_C3", "function": "VHF match shunt", "value": "20 pF", "kind": "C", "C_pF": 20, "band_MHz": 150, "kw": ["GQM1875C2E200JB12D", "GQM 20pF 0603"]},
    {"ref": "MVHF_Cblk", "function": "VHF DC block", "value": "30 pF", "kind": "C", "C_pF": 30, "band_MHz": 150, "kw": ["GQM1875C2E300GB12D", "GQM 30pF 0603"]},
    # UHF match
    {"ref": "MUHF_Lfeed", "function": "VCC choke shared", "value": "100 nH", "kind": "L", "L_nH": 100, "band_MHz": 440, "Q": 40, "kw": ["0603CS-R10XGRW", "100nH inductor Coilcraft 0603"]},
    {"ref": "MUHF_C1", "function": "UHF match shunt", "value": "100 pF", "kind": "C", "C_pF": 100, "band_MHz": 440, "kw": ["100B101JW500XT", "100A101JT150XT", "GQM1875C2E101GB12D", "600S101JT250XT"]},
    {"ref": "MUHF_L1", "function": "UHF match series", "value": "7.5 nH", "kind": "L", "L_nH": 7.5, "band_MHz": 440, "Q": 55, "kw": ["0603DC-7N5XGRW", "7.5nH Coilcraft"]},
    {"ref": "MUHF_C2", "function": "UHF match shunt", "value": "15 pF", "kind": "C", "C_pF": 15, "band_MHz": 440, "kw": ["GQM1875C2E150JB12D", "GQM 15pF 0603"]},
    {"ref": "MUHF_Cblk", "function": "UHF DC block", "value": "56 pF", "kind": "C", "C_pF": 56, "band_MHz": 440, "kw": ["GQM1875C2E560GB12D", "GQM 56pF 0603"]},
    # VHF filter
    {"ref": "C15", "function": "VHF filter shunt", "value": "33 pF", "kind": "C", "C_pF": 33, "band_MHz": 150, "kw": ["GQM1875C2E330JB12D", "GJM1885C1H330"]},
    {"ref": "L5", "function": "VHF trap inductor", "value": "36 nH", "kind": "L", "L_nH": 36, "band_MHz": 150, "Q": 48, "kw": ["0603DC-36NXGRW", "36nH Coilcraft 0603DC"]},
    {"ref": "C16", "function": "VHF trap capacitor", "value": "2.7 pF", "kind": "C", "C_pF": 2.7, "band_MHz": 150, "kw": ["GQM1875C2E2R7BB12D", "GJM 2.7pF"]},
    {"ref": "C17", "function": "VHF filter shunt", "value": "75 pF", "kind": "C", "C_pF": 75, "band_MHz": 150, "kw": ["GQM1875C2E750FB12D", "GQM 75pF 0603"]},
    {"ref": "L6", "function": "VHF trap inductor", "value": "22 nH", "kind": "L", "L_nH": 22, "band_MHz": 150, "Q": 55, "kw": ["0603DC-22NXGRW", "22nH Coilcraft 0603DC"]},
    {"ref": "C18", "function": "VHF trap capacitor", "value": "12 pF", "kind": "C", "C_pF": 12, "band_MHz": 150, "kw": ["GQM1875C2E120JB12D"]},
    {"ref": "C19", "function": "VHF filter shunt", "value": "68 pF", "kind": "C", "C_pF": 68, "band_MHz": 150, "kw": ["GQM1875C2E680JB12D"]},
    {"ref": "L7", "function": "VHF trap inductor", "value": "24 nH", "kind": "L", "L_nH": 24, "band_MHz": 150, "Q": 52, "kw": ["0603CS-24NXGRW", "24nH Coilcraft 0603", "0603DC-24N"]},
    {"ref": "C20", "function": "VHF trap capacitor", "value": "15 pF", "kind": "C", "C_pF": 15, "band_MHz": 150, "kw": ["GQM1875C2E150JB12D"]},
    {"ref": "C21", "function": "VHF filter shunt", "value": "27 pF", "kind": "C", "C_pF": 27, "band_MHz": 150, "kw": ["GQM2195C2E270JB12D", "600S270JT250XT", "GQM 27pF 0805"]},
]


def pick_best_cap(cands: list[dict], C_pF: float, Vmin: float, Ineed: float) -> dict | None:
    tol = max(0.05 * C_pF, 0.05) * 1e-12
    C_F = C_pF * 1e-12
    scored = []
    for c in cands:
        if not c.get("active") or not c.get("is_c0g") or not c.get("is_rf"):
            continue
        if abs(c["value_F"] - C_F) > tol:
            continue
        if c.get("voltage") is None or c["voltage"] < Vmin:
            continue
        if c.get("stock", 0) <= 0:
            continue
        if not c.get("digikey_pn"):
            continue
        pkg = c.get("package") or ""
        irms_each = irms_est_cap(pkg, c.get("series") or "", c["mpn"])
        n_par = max(1, math.ceil(Ineed / irms_each)) if Ineed > 0 else 1
        # Prefer fewer parallels (RF current), then compact 0603/0805 GQM / ATC 100B
        fam = 0 if any(x in c["mpn"] for x in ("100B", "GQM187", "GQM219", "600S")) else (
            0.5 if "100A" in c["mpn"] or "GQM" in c["mpn"] else (1 if "GJM" in c["mpn"] else 3)
        )
        # Penalize large RF porcelain / 1111 unless it uniquely avoids many parallels
        pkg_pen = {"0603": 0, "0805": 0.3, "0402": 1.5, "0505": 0.8, "1111": 4.0, "1206": 2}.get(pkg, 4)
        if "GQM22" in c["mpn"]:
            pkg_pen += 3.0
        score = fam + pkg_pen + 5.0 * (n_par - 1) - 0.005 * c["voltage"]
        scored.append((score, n_par, irms_each, c))
    if not scored:
        return None
    scored.sort(key=lambda x: x[0])
    score, n_par, irms_each, c = scored[0]
    out = dict(c)
    out["n_parallel"] = n_par
    out["irms_est_each_A"] = irms_each
    out["DWV_est_V"] = murata_dwv(c["voltage"]) if "Murata" in (c.get("manufacturer") or "") or c["mpn"].startswith(("GQM", "GJM")) else c["voltage"] * 2.5
    out["DWV_note"] = MURATA_DWV_NOTE
    return out


def pick_best_ind(cands: list[dict], L_nH: float, Ineed: float, srf_min: float, Qmin: float) -> dict | None:
    scored = []
    for c in cands:
        if not c.get("active") or c.get("stock", 0) <= 0:
            continue
        if abs(c["value_H"] * 1e9 - L_nH) > max(0.06 * L_nH, 0.25):
            continue
        if not c.get("digikey_pn"):
            continue
        irms = c.get("irms") or 0
        if irms <= 0:
            continue
        n_par = max(1, math.ceil(Ineed / irms))
        srf = c.get("srf_Hz") or 0
        # soft SRF for chokes near 1.4 GHz
        srf_pen = 0 if srf >= srf_min else (1 if srf >= 0.9 * srf_min else 5)
        tol = c.get("tol_pct")
        tol_ok = tol is not None and tol <= 2.0
        if not tol_ok:
            continue
        q = c.get("Q") or 0
        q_pen = 0 if q >= Qmin or q == 0 else 2
        fam = 0 if any(x in c["mpn"] for x in ("DC-", "HP-", "HQ-")) else 1
        score = fam + srf_pen + q_pen + 0.4 * n_par - 0.1 * irms
        scored.append((score, n_par, c))
    if not scored:
        return None
    scored.sort(key=lambda x: x[0])
    score, n_par, c = scored[0]
    out = dict(c)
    out["n_parallel"] = n_par
    return out


def main() -> None:
    ensure_dirs()
    stress = {r["ref"]: r for r in json.loads((RESULTS / "pa_match_stress.json").read_text())["requirements"]}
    # map trap refs
    for ref, r in list(stress.items()):
        if "||" in ref:
            for sub in ref.split("||"):
                stress[sub.strip()] = r

    cfg = load_config()
    cache = ResponseCache(cfg.cache_dir)
    dk = DigiKeyClient(cfg.digikey_client_id, cfg.digikey_client_secret, sandbox=False, cache=cache)
    jlc = JlcSearchClient(cache=cache)

    selections = []
    for item in SHOP:
        print(f"Selecting {item['ref']} {item['value']} ...")
        req = stress.get(item["ref"]) or stress.get(
            {"L5": "L5||C16", "C16": "L5||C16", "L6": "L6||C18", "C18": "L6||C18", "L7": "L7||C20", "C20": "L7||C20"}.get(
                item["ref"], item["ref"]
            )
        )
        if req is None:
            # synthesize from item only
            req = {
                "Vpk_3to1": 0,
                "Irms_3to1": 0,
                "Vpk_open_short": 0,
                "Irms_open_short": 0,
                "V_rated_min": 50,
                "Irms_rated_min": 0.1,
                "DWV_min": 0,
            }
        Vmin = req["V_rated_min"]
        Ineed = req["Irms_rated_min"]

        cands: list[dict] = []
        seen = set()
        for kw in item["kw"]:
            for p in dk_search(dk, kw):
                if item["kind"] == "C":
                    n = normalize_cap(p)
                else:
                    n = normalize_ind(p)
                if not n or n["mpn"] in seen:
                    continue
                seen.add(n["mpn"])
                cands.append(n)
        print(f"  candidates: {len(cands)}")

        if item["kind"] == "C":
            part = pick_best_cap(cands, item["C_pF"], Vmin, Ineed)
            # jlcsearch extras
            try:
                q = CapacitorQuery(
                    capacitance_farads=item["C_pF"] * 1e-12,
                    min_voltage=Vmin,
                    package_min="0603",
                    ceramic_only=True,
                    rf_high_q=True,
                    hide_out_of_stock=True,
                )
                for m in jlc.search_capacitors(q)[:20]:
                    if part and (m.mpn in part["mpn"] or part["mpn"].startswith(m.mpn[:12])):
                        part["lcsc"] = m.distributor_pn
            except Exception as e:
                print(f"  jlc: {e}")
        else:
            f_hi = 480e6 if "UHF" in item["ref"] or "match" in item["function"].lower() or "choke" in item["function"].lower() else 175e6
            # choke: 3× band; filter: ≥1.5 GHz
            if "choke" in item["function"].lower() or "Lfeed" in item["ref"]:
                srf_min = 3 * f_hi
            else:
                srf_min = max(1.5e9, 3 * f_hi)
            part = pick_best_ind(cands, item["L_nH"], Ineed, srf_min, item.get("Q", 40))

        if part:
            try_sparam(part["mpn"], part.get("manufacturer") or "", part.get("datasheet"))
            if item["kind"] == "C" and not part.get("lcsc"):
                part["lcsc"] = lcsc_for_mpn(jlc, part["mpn"], item["C_pF"] * 1e-12)
            print(
                f"  -> {part.get('n_parallel', 1)}x {part['mpn']} DK={part.get('digikey_pn')} "
                f"I={part.get('irms') or part.get('irms_est_each_A')} stock={part.get('stock')}"
            )
        else:
            print("  -> NONE")

        selections.append(
            {
                "ref": item["ref"],
                "function": item["function"],
                "value": item["value"],
                "kind": item["kind"],
                "Vpk_3to1": req["Vpk_3to1"],
                "Irms_3to1": req["Irms_3to1"],
                "Vpk_os": req["Vpk_open_short"],
                "Irms_os": req.get("Irms_open_short"),
                "V_rated_min": Vmin,
                "Irms_rated_min": Ineed,
                "DWV_min": req["DWV_min"],
                "chosen": part,
            }
        )

    dump_json(RESULTS / "pa_parts_selection.json", {"selections": selections, "dwv_policy": MURATA_DWV_NOTE})

    csv_path = RESULTS / "proposed_parts.csv"
    with csv_path.open("w", newline="") as f:
        w = csv.DictWriter(
            f, fieldnames=["ref", "value", "MPN", "manufacturer", "Digi-Key PN", "LCSC PN", "footprint"]
        )
        w.writeheader()
        for row in selections:
            p = row["chosen"]
            if not p:
                w.writerow({"ref": row["ref"], "value": row["value"], "MPN": "", "manufacturer": "", "Digi-Key PN": "", "LCSC PN": "", "footprint": ""})
                continue
            pkg = p.get("package") or "0603"
            npar = p.get("n_parallel") or 1
            # footprint: standard KiCad SMD; note parallel in MPN field
            if row["kind"] == "C":
                fp = f"Capacitor_SMD:C_{pkg}_2012Metric" if pkg == "0805" else (
                    f"Capacitor_SMD:C_{pkg}_1608Metric" if pkg == "0603" else (
                        f"Capacitor_SMD:C_{pkg}_1005Metric" if pkg == "0402" else f"Capacitor_SMD:C_{pkg}"
                    )
                )
                if pkg == "1111":
                    fp = "Capacitor_SMD:C_1111_2828Metric"
                if pkg == "0505":
                    fp = "Capacitor_SMD:C_0505_1313Metric"
            else:
                fp = f"Inductor_SMD:L_{pkg}_1608Metric" if pkg == "0603" else (
                    f"Inductor_SMD:L_{pkg}_1005Metric" if pkg == "0402" else f"Inductor_SMD:L_{pkg}"
                )
            mpn = p["mpn"] if npar == 1 else f"{npar}x {p['mpn']}"
            w.writerow(
                {
                    "ref": row["ref"],
                    "value": row["value"],
                    "MPN": mpn,
                    "manufacturer": p.get("manufacturer") or "",
                    "Digi-Key PN": p.get("digikey_pn") or "",
                    "LCSC PN": p.get("lcsc") or "",
                    "footprint": fp,
                }
            )
    print(f"Wrote {csv_path}")


if __name__ == "__main__":
    main()
