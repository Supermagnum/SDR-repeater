# RF filter, EMC, parasitics, and voltage/current analysis

**Project:** SDR Multiband Repeater (KiCad 10)  
**Date:** 2026-12-10  
**Revision:** 3  
**Scope:** Schematic-level analysis from exported netlist. Layout EM / via-fence / 50 Ω stackup checks are **PENDING LAYOUT** (PCB has 103 footprints placed, **0** track segments, vias, or zones).  
**Rule:** At the time of this report, KiCad design files were not modified; proposed fixes are listed here only.

**Follow-on (Design C, same day):** dual GRF5604 schematic on `design-c-dual-pa` supersedes the single-PA “not dual-band 50 Ω” match verdict for new work — see [pa-match-and-parts.md](pa-match-and-parts.md) and [schematic-change-log.md](schematic-change-log.md). Machine-readable outputs for this report: [PCB/analysis/results/](../PCB/analysis/results/) (`detectors_v3.json`, `filter_il_breakdown_v3.json`, `pa_load_stress_v3.json`, `isolation_v3.json`, `swr_thresholds_v3.h`, …). Plots: [img/](img/) (`*_v3.png`, filter figures). Re-run: [PCB/analysis/README.md](../PCB/analysis/README.md). Module BOM: [bom.md](bom.md).

---

## Revision 3 changes

| Topic | Rev2 (superseded where noted) | Rev3 | Why |
|-------|-------------------------------|------|-----|
| Detector Cvideo | 100 pF in SPICE; claim “mean DC independent of C” | **As-drawn 10 nF**, ≥5τ (600 µs); report ripple + settled DC | Peak-detector settle depends on τ=R·C |
| Detector Thevenin | Source Vpk = sqrt(2·P·50) (under-drove available power) | Voc_pk = **2·sqrt(2·P·50)** | Matched available-power definition |
| Detector @ 5 W fwd (as-drawn) | ~0.21–0.24 V (*superseded*) | **~0.56–0.62 V** settled | Correct Thevenin + 10 nF |
| Validation | Not gated | V1 **0.730 V**, V2 **1.976 V** (PASS) | Must pass before curves |
| Firmware header | `swr_thresholds_v2.h` | **`swr_thresholds_v3.h`** (v2 marked superseded) | Regenerated |
| Detector design | As-drawn only | Options (a)(b)(c) + recommendation | Proposal only |
| PA stress | Forced 5 W forward at J1 only | Physical Thevenin (P falls into mismatch) + forced-5 W as **labelled upper bound** | Realistic PA |
| PA load Z | Not plotted | Smith chart vs 50 Ω `ZRF_OUT` | GRF5604DS |
| VHF IL | Total only | Dissipation / mismatch / U3 / U4 / U2 split + retune proposal | Tuning vs Q |
| PE42820 Touchstone | Datasheet min ISO 34 dB only | **`docs/pe42820_s-parameters.zip`** → vendor S3P (RF1/RF2 ON) | Zip added in docs |
| PE4312 Touchstone | Datasheet tables (`pe4312ds.pdf` in docs/) | Official `.s2p` still absent | — |
| Firmware sequencing | Mention only | **New §11** with datasheet delays | Hot-switch FAIL + 34 dB ISO |
| Spur / BOM / ISO BELOW TARGET / PENDING LAYOUT | Kept | Kept | Per task; also note Nkom licence check for spur |

**Verdicts that changed from Revision 2:**

| Area | Rev2 | Rev3 |
|------|------|------|
| Detectors abs-max | PASS (~0.31 V) | PASS (~0.76 V @ 6 W open) — still PASS; numbers up |
| Detector usability @ 1.2:1 | Implied OK | **MARGINAL** as-drawn (Vr≈5 mV); prefer AD8307 |
| PA match tuning | Not assessed | **Not dual-band 50 Ω** (simplified ladder \|Γ\| high; BOM ≈ UHF EVB) |
| Forced-5 W stress | Primary | **Upper bound only**; physical P lower into mismatch |
| VHF IL retune | Candidate Q only | Best-effort RL≈18.5 dB / IL≈0.67 dB (still &lt;20 dB RL) |
| TX→RX isolation | Datasheet 34 dB BELOW TARGET | S3P: VHF ≈52 dB meets 50 dB (this file); UHF ≈42.5 dB still BELOW TARGET; DS min 34 dB = floor |

---

## Revision 2 changes (history)

| Topic | Rev1 → Rev2 |
|-------|-------------|
| LFCN/RDC | Zero-phase rebuilds → vendor complex Touchstone |
| Spur limit | −36 dBm → CEPT ERC/REC 74-01 Annex 6 (−13 dBm / ≈50 dBc @ 5 W) |
| Stress | J1×(1+\|Γ\|) → nodal ABCD; removed invented 0.7× |
| TX→RX | PASS → **BELOW TARGET** (34 vs 50 dB) |
| RFIC abs max | +10 dBm assumption → **TBD from Heimdall X1** |

---

## 1. Summary

| Area | Verdict | Notes |
|------|---------|-------|
| VHF harmonic filter | **MARGINAL** | IL max **1.47 dB**; dissipation ≈0.88 dB mean, mismatch ≈0.08–0.16 dB; RL 14.3 dB (Q-independent) |
| VHF retune proposal | Incomplete vs RL≥20 | Best grid: RL **18.5 dB**, IL **0.67 dB** (proposal only) |
| UHF LFCN-490+ vendor | **PASS** | IL ≤ **1.05 dB** (Unit1) |
| Forced-5 W stress (upper bound) | **FAIL** open/short | See `stress_v2.json` |
| Physical-source stress | Mixed | P at J1 falls with \|Γ\|; Full\|Γ\|=1 still stresses traps (NO_MPN); 0603HP Irms often exceeded in upper-bound/physical Full\|Γ\| |
| PE42820 CW power | **PASS** | 37 dBm ≪ 45.5 dBm |
| PE42820 hot-switch | **FAIL** | +30 dBm typ — see §11 sequence |
| TX→RX isolation | **Mixed** | Vendor S3P: VHF **≈52 dB** (meets 50 dB on this file); UHF **≈42.5 dB** **BELOW TARGET**; DS min still 34 dB |
| Detectors validation | **PASS** | V1=0.730 V; V2=1.976 V |
| Detectors as-drawn / ADS1118 | **PASS** abs-max | Worst 0.765 V ≪ 3.6 V; PGA **1.024 V** |
| Detector @ 1.2:1 reverse | **MARGINAL** | As-drawn Vr ~1–5 mV |
| Recommended detector | AD8307 + 6 dB pad | Proposal only |
| SWR 1.2:1 / directivity | **MARGINAL** | Typ Dir 20 dB (*unchanged*) |
| Isolation layout | **PENDING LAYOUT** | ≥50 dB board-to-board |
| BOM | **FAIL** | 35 issues (*unchanged*) |
| Spurious | 74-01 −13 dBm | Also verify **Nkom** licence conditions |

### Top issues

1. **FAIL — Hot-switch** — blank PA before `TR_SW` (§11).  
2. **BELOW TARGET — TX→RX ISO @ UHF** — vendor S3P ≈42.5 dB vs 50 dB (VHF ≈52 dB on same file); DS guaranteed min still 34 dB.  
3. **FAIL/upper-bound — capacitor/trap voltage** under forced 5 W and Full\|Γ\| physical cases.  
4. **BOM C1 / C9** (*unchanged*).  
5. **MARGINAL — VHF IL / RL** — retune or redesign for RL≥20 dB.  
6. **PA match** — BOM tracks UHF EVB; confirm VHF load-line separately.  
7. **PENDING LAYOUT**.

---

## 2. Tools and vendor models

| Tool | Version |
|------|---------|
| ngspice | **41** (conda-forge / Miniforge3) |
| scikit-rf | 2.3.0 |
| KiCad / kicad-cli | 10.0.8 |

### Touchstone / SPICE inventory

- In `docs/`: `LFCN-490+_S2P.zip` only (unzipped under `PCB/analysis/models/vendor/`).  
- Also in vendor/: RDC-20-52-10W+ S4P, BAT15-03W SPICE+SPAR.  
- **Datasheets present and used:** `docs/pe42820ds.pdf`, `docs/pe4312ds.pdf` (IL, ISO min, hot-switch, switching times).  
- **PE42820 Touchstone present:** `docs/pe42820_s-parameters.zip` (unzipped to `PCB/analysis/models/vendor/PE42820/`, zip untouched).  
  - RF1 ON / RF2 ON `.s3p`, 10 MHz–6.01 GHz, Z0=50 Ω, P1=RFC / P2=RF1 / P3=RF2 (Readme).  
  - Conditions: 25 °C, VDD=3.4 V, SN4, de-embedded. Applies to **U3 and U4**.  
- **Still required:** pSemi **PE4312** official `.s2p` (U6, U7) — only the PDF is in `docs/` so far.

---

## 3. Filters (IL breakdown + retune)

Plots (prior rev2 vendor plots still valid): `img/vhf_filter_sparams_v2.png`, `img/uhf_lfcn490_vendor_sparams.png`.  
JSON: `PCB/analysis/results/filter_il_breakdown_v3.json`, `filters_v2.json`.

### Passband IL split (VHF 130–175 MHz, assumed/candidate Q)

| Contribution | dB | Source |
|--------------|-----|--------|
| Filter dissipation (mean) | **0.88** | IL − mismatch loss |
| Filter mismatch @ RL min 14.3 dB | **0.16** max / 0.08 mean | −10 log10(1−\|Γ\|²) |
| Filter IL max / mean | **1.47 / 0.96** | `sim_filters` |
| U3 IL | 0.30 | PE42820 DS typ |
| U4 IL | 0.30 | PE42820 DS typ |
| U2 mainline | 0.25 | RDC DS order |
| TX chain estimate (mean) | **≈1.81** | sum |

High-Q check (Q≈5000): IL max falls to **0.20 dB** while RL min stays **≈13.8 dB** → **RL is a tuning problem, not a Q problem**.

### Retune proposal (schematic not edited)

Pad C ≈ **0.2 pF**/shunt node. E24 grid on C15/C17/C19/C21:

| | As-drawn | Proposed |
|--|----------|----------|
| RL min | 14.3 dB | **18.5 dB** (best found; still &lt;20 dB target) |
| IL max | 1.47 dB | **0.67 dB** |
| C15/C17/C19/C21 | 33/75/68/27 pF | **24/36/33/18 pF** |
| L5/L6/L7 | 36/22/24.5 nH | unchanged in best |

Meeting **RL ≥ 20 dB** across the full band likely needs trap/L retune or an extra match section.

### Spurious (unchanged limit)

CEPT ERC/REC 74-01 Annex 6 amateur → **−13 dBm / ≈50 dBc @ 5 W**. Also verify **Nkom** national licence conditions before field use.

---

## 4. PA output network and stress

### GRF5604 (docs/GRF5604DS.pdf)

| Item | Value |
|------|-------|
| `ZRF_OUT` | **50 Ω** with 5-element match |
| VCC | 3–5.25 V (typ 5 V) |
| OP1dB | typ **38 dBm** on 450–470 MHz EVB set |
| EVB BOM | M14=0908SQ **23 nH**, M18≈**2.2 nH**, M3=**33 pF**, M19=**27 pF** — close to as-drawn L3/L4/C6/C10 |
| VSHDN | TRISE **3300 ns**, TFALL **32 ns** |
| VSWR note | Abs-max table: Load VSWR ≤ **3.5:1** for **PIN** rating — not a published output VSWR survival rating |

### Impedance at RFOUT

Plot: ![Smith](img/pa_load_smith_v3.png) — `results/pa_load_stress_v3.json`.

Simplified ABCD ladder from netlist values shows high \|Γ\| vs 50 Ω on both VHF and UHF (model limitation + BOM aligned with **UHF EVB** tuning set). **Verdict:** network is **not demonstrated as a dual-band 50 Ω** load for 130–175 and 400–480 without band-specific retune / switched match. Contact Guerrilla RF apps for VHF EVB values (DS Note 2).

### Stress methods

1. **Forced 5 W / 6 W forward at J1** — `results/stress_v2.json` — **labelled upper bound only** (*Rev2 method kept*).  
2. **Physical Thevenin** — available Pav=5 W, Rth=50 Ω, Voc_pk=2·sqrt(2·Pav·50); power at J1 **falls** with mismatch; flag if \|V_pin\|pk &gt; 2·VCC=10 V.

Physical highlights (Pav=5 W model): Normal cases deliver well under 5 W at J1 with the present Z; Full\|Γ\|=1 still produces high trap V/I (e.g. L6∥C18 Vpk up to ~99 V / Irms ~2.6 A @ 150 MHz — **NO_MPN**, required ratings). Candidate **0603HP** Irms 0.7–0.9 A is **insufficient** for those trap circulating currents under Full\|Γ\| / upper-bound cases — use higher-Irms inductors or limit VSWR/Pout in firmware.

Murata **SimSurfing** RF voltage curves still required for final C PASS/FAIL (Vdc comparison only interim).

---

## 5. Detectors / U5 (method fixed)

### Validation (required PASS)

| Test | Result | Expect | Pass |
|------|--------|--------|------|
| V1: 1 Vpk ideal → BAT15 → 10 kΩ‖10 nF | **0.730 V** DC, ripple ~0.23 mV | 0.70–0.85 V | YES |
| V2: 18 dBm available, 50 Ω term, diode across | **1.976 V** DC, ripple ~0.82 mV | ≈2 V | YES |

`results/detector_validation_v3.json`. Voc_pk = 2·sqrt(2·P·50).

### Topology (netlist)

C22 DC block → **R6=33 Ω + R8=18 Ω** (≈51 Ω terminate; diode at 18/51 tap) → BAT15 → **R10=10 kΩ ‖ C24=10 nF** (τ=100 µs) → ADS1118. Abs max 3.6 V @ VDD=3.3 V.

*Supersedes Rev2:* “mean DC independent of C” and Cvideo=100 pF decks.

### As-drawn transfer (10 nF, ≥5τ)

Plots: ![VHF](img/detector_transfer_vhf_v3.png) ![UHF](img/detector_transfer_uhf_v3.png)

| P_det (dBm) | V_DC @ 150 MHz | Ripple |
|-------------|----------------|--------|
| 12 | ~0.21 V | &lt;1 mV |
| 18 | **0.580 V** | ~0.4 mV |
| 22 | ~1.06 V | few mV |

*Supersedes Rev2 ~0.22 V @ 18 dBm.*

### Band × case (5 W / 6 W, min–max over Dir phase)

| Band | Case @ 5 W | V_fwd | V_rev |
|------|------------|-------|-------|
| VHF | Normal | 0.563–0.565 | 0.001–0.005 |
| VHF | Warning | 0.560–0.568 | 0.074–0.108 |
| VHF | Halt | 0.558–0.570 | 0.181–0.212 |
| VHF | Open/Short | 0.552–0.576 | 0.534–0.570 |
| UHF | Normal | 0.611–0.624 | 0.000–0.025 |
| UHF | Open/Short | 0.553–0.686 | 0.504–0.668 |

@ **6 W Open** UHF worst ≈ **0.765 V** → PGA **1.024 V**; abs-max OK (margin ≈2.84 V).  
Header: `results/swr_thresholds_v3.h` (*supersedes v2*).

### Design options (proposal only)

| Option | Reverse @ 1.2:1 (VHF) | Dynamic range | Temp −20…+60 °C | ADS1118 | 6 W open abs-max margin |
|--------|----------------------|---------------|-----------------|---------|-------------------------|
| (a) as-drawn tap | ~1–5 mV | ~0–1.06 V (−10…+22 dBm) | Schottky ±30–80 mV class | FSR 1.024 | ~2.84 V |
| (b) diode across 51 Ω | ~0.11 V @ Normal | higher volts (≈2 V @ 18 dBm) | same Schottky drift | FSR ≥2.048 | still &lt;3.6 V |
| (c) **AD8307** @ 3.3 V | ~1.95–2.08 V (log) | ~25 mV/dB | ≈±1–2 dB class (DS) | FSR 4.096 | ~0.95 V @ 22 dBm; **need 6 dB pad** (IC Pin max ~+17 dBm) |

**Recommend (c) AD8307 + ≥6 dB pad** (Analog Devices AD8307ARZ; DS not in repo — required download). Runner-up: (b) if staying discrete.  
JSON: `results/detector_options_v3.json`.

---

## 6. Isolation / EMC

Source: vendor PE42820 S3P (`docs/pe42820_s-parameters.zip`) + datasheet min. JSON: `results/isolation_v3.json`.  
*Supersedes Rev2/Rev3-early datasheet-only 34 dB for measured path; DS min 34 dB kept as guaranteed floor.*

| Path | @ 150 MHz (S3P) | @ 440 MHz (S3P) | Verdict |
|------|-----------------|-----------------|---------|
| TX→RX (RF1 ON → RF2 off-port) | ISO **52.5 dB**; leak ≈ **−15.5 dBm** @ 5 W | ISO **42.5 dB**; leak ≈ **−5.5 dBm** | VHF **meets 50 dB on this file**; UHF **BELOW TARGET** (−7.5 dB) |
| Datasheet RFC–RFx min | 34 dB | 34 dB | Production floor — do not drop PE4312 protection |
| PE4312 abs max | OK | OK | ≪ +30 dBm |
| RFIC (default att / 0 dB att) | ≪0 dBm / TBD | ≪0 dBm / TBD | abs max **TBD from Heimdall X1** |
| U4 VHF↔UHF (RFx–RFx S3P) | ≈55.3 dB | ≈45.5 dB | Above DS min 34 dB on this file |
| Board-to-board | — | — | **PENDING LAYOUT ≥50 dB** |

---

## 7. Parasitics

**PENDING LAYOUT** — L5–L7 colinear pitch flagged (*unchanged*).

---

## 8. BOM

**FAIL** — 35 issues; C1 MP/MPN mismatch; C9 10 µF 0402 (*unchanged*). `results/bom_issues.json`.

---

## 9. Assumptions

1. PE42820 S3P is one unit / 25 °C — not a production min; PE4312 still datasheet-only (no Touchstone in `docs/`).  
2. PA match ABCD is a netlist-value ladder — refine with EVB schematic order / measured Z.  
3. Physical Pav=5 W Thevenin does not replace load-pull.  
4. AD8307 numbers from published DS equation (file not in repo).  
5. Spur: 74-01 + **verify Nkom**.  
6. RFIC abs max TBD.

---

## 10. Reproduce

```bash
cd PCB/analysis
.venv/bin/pip install -r requirements.txt
# ngspice-41 on PATH
.venv/bin/python scripts/sim_detectors_v3.py
.venv/bin/python scripts/sim_detector_options_v3.py
.venv/bin/python scripts/sim_filter_il_v3.py
.venv/bin/python scripts/sim_pa_load_v3.py
.venv/bin/python scripts/sim_filters_v2.py
.venv/bin/python scripts/sim_stress_v2.py      # forced-5W upper bound
.venv/bin/python scripts/sim_isolation_v3.py   # PE42820 vendor S3P
# unzip -n ../../docs/pe42820_s-parameters.zip -d models/vendor/PE42820/
```

---

## 11. Firmware TX/RX sequencing

Required because hot-switch is **FAIL** at 5 W and on-board TX→RX ISO is only **34 dB**.

### Datasheet timing

| Event | Spec | Source |
|-------|------|--------|
| PE42820 switching | typ **15 µs**, max **25 µs** (50% CTRL → 90/10% RF) | pe42820ds Table 3 |
| PE42820 settling | typ 30 µs, max **45 µs** | pe42820ds |
| PE4312 switching | typ **500 ns**, max **800 ns** | pe4312ds Table 3 |
| GRF5604 VSHDN rise | **3300 ns** | GRF5604DS |
| GRF5604 VSHDN fall | **32 ns** | GRF5604DS |
| Detector video τ | **100 µs** (10 kΩ·10 nF); use ≥**500 µs** for settled SWR | netlist |

### TX start (minimum)

1. Set **U6/U7 → max attenuation** (31.5 dB) — wait ≥ **1 µs** (≫800 ns).  
2. Set **`TR_SW`** to TX (U3 RF1↔RFC) — wait ≥ **45 µs** (settling).  
3. Enable PA (`RF_PA_ENABLE` / VSHDN low) — wait ≥ **3.3 µs** (rise).  
4. Begin **SWR monitoring** after ≥ **500 µs** (5τ) from RF present; prefer 1–3 ms with ADS1118 filtering.

### TX end (reverse)

1. Disable PA first — wait ≥ **0.1 µs** after fall (32 ns) + margin → use **≥10 µs**.  
2. Then change **`TR_SW`** to RX — wait ≥ **45 µs**.  
3. Optionally restore DSA attenuation as needed.

**Never** toggle `TR_SW` with PA enabled at high power (hot-switch typ +30 dBm).

### SWR trip budget

| Step | Time |
|------|------|
| Video settle / ADC sample | ~0.5–3 ms |
| Firmware decide (warn/halt) | application |
| PA disable command → RF off | ≤ **10 µs** class (TFALL 32 ns + GPIO) |
| Then TR_SW safe | after PA off + 45 µs |

Halt on VSWR≥3 / open-short: assert PA off **before** any switch change. No-forward fault while PTT: treat as PA/switch fault.

---

## 12. GRF5604 EVB vs as-drawn output match (check)

**Source:** `docs/GRF5604DS.pdf` — ZRF_OUT = 50 Ω with 5-element match; 450–470 MHz EVB BOM; OP1dB typ 38 dBm @ VCC = 5 V.  
**Method:** Ideal L/C ABCD. Terminate RF_OUT in **50 Ω**; report Z at the PA pin and first-order achievable power \(P \approx V_\mathrm{CC}^2/(2\,\mathrm{Re}(Z_\mathrm{pin}))\). Return loss at RF_OUT with pin = \(R_\mathrm{opt}=V_\mathrm{CC}^2/(2\cdot 6.31\,\mathrm{W})\approx 1.98\,\Omega\). JSON: `PCB/analysis/results/pa_match_evb_check.json`.

**EVB topology (450–470 tune):** M14=23 nH choke; M12∥M12A=35 pF shunt; M18=2.2 nH series; M19=27 pF shunt; M23=100 pF series; M20=1.8 pF shunt.  
**As-drawn (netlist):** L3=23 nH choke; C6=33 pF ∥ C7=6.8 pF shunt; L4=2.4 nH series; C10=27 pF ∥ C12=3 pF shunt.

### EVB validation @ 450–470 MHz

| Metric | Result |
|--------|--------|
| Z_pin @ 460 MHz (RF_OUT=50 Ω) | **1.24 − j3.64 Ω** |
| P_achievable from Re(Z_pin) | **≈40.0 dBm** (vs DS typ **38 dBm**) |
| RL at RF_OUT (pin=R_opt) | ≈2.2–2.5 dB |

**Verdict:** With a 50 Ω termination the EVB match presents a ~1.2 Ω real load-line at the pin — consistent with a ~6 W / 5 V UHF PA. That confirms the datasheet **50 Ω output match** for 450–470 MHz (ideal-L/C model; X residual limits port RL vs active-device S22 &lt; −8.5 dB in the DS).

### As-drawn network (same method)

| Band | Re(Z_pin) | P_achievable | RL at RF_OUT (pin=R_opt) |
|------|-----------|--------------|---------------------------|
| 130–175 MHz | **11–44 Ω** | **24.5–30.4 dBm** | ≈0.8 dB |
| 400–480 MHz | **1.2–1.4 Ω** | **39.6–40.0 dBm** | ≈1.9–3.6 dB |

**Conclusion:** As-drawn tracks the UHF EVB on **400–480 MHz** (~40 dBm class into 50 Ω). On **130–175 MHz** both the EVB values and the as-drawn network present a high real impedance → only ~¼–1 W class achievable under the same VCC-limited estimate. A VHF-specific match (or switched match) is required for 5 W on VHF.

---

*Revision 3 — netlist `PCB/analysis/sdr-repeater.net`, scripts `*_v3.py` / `*_v2.py`, vendor models under `PCB/analysis/models/vendor/`.*
