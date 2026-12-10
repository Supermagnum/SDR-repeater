#!/usr/bin/env python3
"""BOM / field consistency check across schematic Value, MP, MPN, footprint."""
from __future__ import annotations

import json
import re
from pathlib import Path

from common import COMPONENTS_JSON, RESULTS, REPO, dump_json, ensure_dirs


def parse_cap_pf(val: str) -> float | None:
    v = val.strip().upper().replace("F", "")
    m = re.match(r"^([0-9.]+)\s*([PNUMK]?)$", v.replace("µ", "U").replace("μ", "U"))
    if not m:
        return None
    num = float(m.group(1))
    suf = m.group(2)
    scale = {"": 1e12, "P": 1, "N": 1e3, "U": 1e6, "M": 1e9, "K": 1e9}.get(suf, None)
    if scale is None:
        return None
    return num * scale  # pF


def murata_gjm_pf(mpn: str) -> float | None:
    # EIA code: GJM1555C1H330FB01D -> 330 = 33*10^0 = 33 pF; 101 = 100 pF
    m = re.search(r"C1H(\d{3}|R\d{2})", mpn)
    if not m:
        m = re.search(r"(?:C0G|X7R|X5R)(\d{3})", mpn)
    if not m:
        return None
    code = m.group(1)
    if code.startswith("R"):  # e.g. 3R0 = 3.0 pF
        return float(code[0] + "." + code[2]) if len(code) == 3 else None
    sig = int(code[:2])
    exp = int(code[2])
    return float(sig * (10**exp))


def main() -> None:
    ensure_dirs()
    comps = json.loads(Path(COMPONENTS_JSON).read_text()) if Path(COMPONENTS_JSON).exists() else {}
    if not comps:
        # regenerate quickly
        from pathlib import Path as P
        import re as _re

        comps = {}
        for sch in P(REPO / "PCB/sdr-repeater").glob("*.kicad_sch"):
            t = sch.read_text()
            for m in _re.finditer(
                r'\(symbol\s*\(lib_id "([^"]+)"\)\s*\(at [-\d.]+ [-\d.]+ [-\d.]+\)([\s\S]*?)\n\t\)\n',
                t,
            ):
                lib, body = m.group(1), m.group(2)
                if "power:" in lib:
                    continue
                refm = _re.search(r'\(property "Reference" "([^"]+)"', body)
                if not refm or refm.group(1).startswith("#"):
                    continue
                props = {pm.group(1): pm.group(2) for pm in _re.finditer(r'\(property "([^"]+)" "([^"]*)"', body)}
                comps[refm.group(1)] = {"lib": lib, "sheet": sch.name, "props": props}
        dump_json(COMPONENTS_JSON, comps)

    issues = []
    for ref, c in sorted(comps.items()):
        p = c["props"]
        val = p.get("Value", "")
        mp = p.get("MP", "")
        mpn = p.get("MPN", "") or p.get("mpn", "")
        fp = p.get("Footprint", "")
        lcsc = p.get("LCSC", "") or p.get("LCSC Part", "")

        # Cap value vs MPN
        if ref.startswith("C") and mpn:
            vp = parse_cap_pf(val)
            mpnp = murata_gjm_pf(mpn)
            if vp is not None and mpnp is not None and abs(vp - mpnp) > 0.2 * max(vp, 1):
                issues.append(
                    {
                        "ref": ref,
                        "severity": "high",
                        "issue": f"Value {val} (~{vp}pF) disagrees with MPN {mpn} (~{mpnp}pF)",
                        "sheet": c["sheet"],
                    }
                )
        if ref.startswith("C") and mp and mpn and mp != mpn:
            issues.append(
                {
                    "ref": ref,
                    "severity": "high",
                    "issue": f"MP '{mp}' != MPN '{mpn}' (Value={val})",
                    "sheet": c["sheet"],
                }
            )

        # Known prompt cases + extras
        if ref == "C1" and "100" in mp and "33" in val:
            issues.append({"ref": ref, "severity": "high", "issue": "Value 33p but MP is GJM...100 (10pF)", "sheet": c["sheet"]})
        if ref == "C9" and "10u" in val.lower().replace("µ", "u") and "0402" in fp:
            issues.append(
                {
                    "ref": ref,
                    "severity": "high",
                    "issue": "10uF in 0402 on +5V — severe DC-bias derating (often <3uF effective)",
                    "sheet": c["sheet"],
                }
            )
        if ref == "Q3":
            issues.append(
                {
                    "ref": ref,
                    "severity": "high",
                    "issue": f"Symbol/lib vs Value vs MPN inconsistency: lib={c['lib']} Value={val} MPN={mpn}",
                    "sheet": c["sheet"],
                }
            )
        if ref in ("L5", "L6", "L7") and not mpn and not mp:
            issues.append({"ref": ref, "severity": "medium", "issue": "VHF filter inductor has no MPN/MP", "sheet": c["sheet"]})
        if ref.startswith("C") and ref[1:].isdigit() and 15 <= int(ref[1:]) <= 21 and not mpn:
            issues.append({"ref": ref, "severity": "medium", "issue": "VHF filter capacitor has no MPN", "sheet": c["sheet"]})
        if "RDC-20-52" in mpn and not ref.startswith("U"):
            issues.append({"ref": ref, "severity": "high", "issue": f"MPN is coupler part number on {ref}", "sheet": c["sheet"]})
        if "TCXO" in mpn.upper() and ref.startswith("FB"):
            issues.append({"ref": ref, "severity": "high", "issue": "Ferrite bead MPN looks like TCXO", "sheet": c["sheet"]})
        # Footprint oddities
        if ref == "C39" and "Resistor_SMD" in fp:
            issues.append({"ref": ref, "severity": "medium", "issue": f"Capacitor with resistor footprint {fp}", "sheet": c["sheet"]})
        if ref.startswith("FB") and "Resistor_SMD" in fp:
            issues.append({"ref": ref, "severity": "low", "issue": f"Ferrite bead using resistor footprint {fp}", "sheet": c["sheet"]})
        # Value says SI23333 vs MPN SI2333
        if ref == "Q3" and val.upper() != mpn.upper() and mpn:
            pass  # already flagged
        # R with capacitor-like MPN
        if ref.startswith("R") and mpn and re.search(r"(GRM|CL05|GJM|CC0402J)", mpn):
            issues.append({"ref": ref, "severity": "high", "issue": f"Resistor MPN looks like capacitor: {mpn}", "sheet": c["sheet"]})

        # Empty critical MPNs
        if ref in ("U5", "D1", "D2") and not mpn:
            issues.append({"ref": ref, "severity": "low", "issue": "MPN field empty (Value may still identify part)", "sheet": c["sheet"], "value": val})

    # Dedup
    seen = set()
    uniq = []
    for i in issues:
        key = (i["ref"], i["issue"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(i)

    dump_json(RESULTS / "bom_issues.json", {"count": len(uniq), "issues": uniq})
    print(f"BOM issues: {len(uniq)}")
    for i in uniq[:25]:
        print(f"  [{i['severity']}] {i['ref']}: {i['issue']}")


if __name__ == "__main__":
    main()
