# PA dual-band output match and part selection

Scope: GRF5604 output match for 130–175 and 400–480 MHz at ~5 W continuous (VSWR halt 3:1), plus Digi-Key selection for the recommended match and VHF filter L5–L7 / C15–C21.

**Schematic status (2026-12):** Design C is implemented on branch `design-c-dual-pa` (`PCB/sdr-repeater/`). Change log: [schematic-change-log.md](schematic-change-log.md). Digi-Key / engineering BOM: [bom.md](bom.md). PDF: [img/design-c-schematic.pdf](img/design-c-schematic.pdf).

Analysis artifacts (machine-readable):

| File | Content |
|------|---------|
| [pa_match_evb_check.json](../PCB/analysis/results/pa_match_evb_check.json) | UHF EVB validation gate |
| [pa_match_design.json](../PCB/analysis/results/pa_match_design.json) | Designs A/B metrics |
| [pa_match_stress.json](../PCB/analysis/results/pa_match_stress.json) | Per-part stress |
| [pa_parts_selection.json](../PCB/analysis/results/pa_parts_selection.json) | Digi-Key picks |
| [pa_parts_resim.json](../PCB/analysis/results/pa_parts_resim.json) | Real-part re-sim |
| [proposed_parts.csv](../PCB/analysis/results/proposed_parts.csv) | Apply list |

Plots: [img/pa_match_design_a.png](img/pa_match_design_a.png), [img/pa_match_design_b.png](img/pa_match_design_b.png), [img/pa_match_design_ab.png](img/pa_match_design_ab.png), [img/pa_match_design_b_rl.png](img/pa_match_design_b_rl.png), [img/pa_match_real_parts.png](img/pa_match_real_parts.png). Re-run: [PCB/analysis/README.md](../PCB/analysis/README.md).

---

## 1. Validation gate (GRF5604 UHF EVB)

Modeled from `docs/GRF5604DS.pdf` EVB output match, exact order:

`M14 23 nH (VCC choke) → M12∥M12A 35 pF → M18 2.2 nH → M19 27 pF → M23 100 pF (series) → M20 1.8 pF`

With Z1 = ∞ at the pin (passive match only), Z_out into 50 Ω:

| Metric | Result |
|--------|--------|
| RL min @ 450–470 MHz | **18.8 dB** |
| Gate RL ≥ 15 dB | **PASS** |

---

## 2. Ropt estimate (caveat)

At 460 MHz, the impedance the EVB match presents **to the RFOUT pin** with a 50 Ω load is Z_pin ≈ 1.24 − j3.64 Ω. The conjugate (optimum load at the pin) is therefore ≈ 1.24 + j3.64 Ω.

A parallel R∥C fit yields **negative C** (inductive residual). The model used for design is therefore a **series R+L**:

- R_series ≈ **1.24 Ω**
- L_series ≈ **1.26 nH**

Extended across 130–480 MHz as that series R+L.

**This is an estimate only**, taken from the EVB match conjugate at one frequency. Confirm with Guerrilla RF (datasheet Note 2) or bench load-pull before freezing the layout.

---

## 3. Match designs

### Design A — single broadband LPF (preferred attempt)

≤7 elements, E12/E24, 0.2 pF pad C, VCC choke included (resized from 23 nH; 23 nH is only ~22 Ω at 150 MHz).

| | Value |
|--|--|
| Network | Lf=160 nH, C1=82 pF, L1=16 nH, C2=24 pF, L2=16 nH, C3=9.1 pF, Cblk=36 pF |
| Flatness (mismatch vs Ropt) | **±1.26 dB pp** (goal ≤ ±1 dB) |
| RL min | **~1.6 dB** (goal ≥ 12 dB) |
| Status | **MISS → Design B** |

![Design A](img/pa_match_design_a.png)

### Design B — per-band match, PE42820 switched (recommended)

Hot-switch rule: **PA bias/RF off before changing PE42820 path** (see PE42820 datasheet).

Shared VCC choke **Lf = 100 nH** (~94 Ω at 150 MHz, ~283 Ω at 450 MHz).

**VHF path (5 elements + choke + DC block)**

| Element | Value |
|---------|-------|
| Lf | 100 nH |
| C1 | 180 pF |
| L1 | 4.7 nH |
| C2 | 180 pF |
| L2 | 33 nH |
| C3 | 20 pF |
| Cblk | 30 pF |

- Flatness **0.09 dB pp**, RL min **14.9 dB**, ML max **0.14 dB**
- Match-only harmonic attenuation @ 2f/3f (band center): **H2 ≈ 18.3 dB**, **H3 ≈ 36.2 dB**

**UHF path (3 elements + choke + DC block)**

| Element | Value |
|---------|-------|
| Lf | 100 nH (shared) |
| C1 | 100 pF |
| L1 | 7.5 nH |
| C2 | 15 pF |
| Cblk | 56 pF |

- Flatness **0.06 dB pp**, RL min **17.5 dB**, ML max **0.08 dB**
- Match-only H2/H3: **≈ 27.1 / 44.4 dB**

![Design B](img/pa_match_design_b.png)

**Efficiency vs EVB (mismatch only):** Design B UHF mean ML ≈ 0.05 dB vs EVB UHF mean ML ≈ 0.02 dB — essentially the same delivered-power penalty; not a drain-efficiency measurement.

PE42820 vendor S3P: `PCB/analysis/models/vendor/PE42820/`.

---

## 4. Per-part stress and Digi-Key selection

Stress method: Rev3 physical-source, **forced 5 W** at the antenna port; continuous = VSWR 3:1 worst phase; short = open/short / |Γ|=1 until SWR trip (**≤ 5 ms**).

Voltage rating target: V_rated ≥ 1.5 × Vpk(3:1). DWV target: vendor DWV ≥ Vpk(open/short).  
Murata GQM/GJM DWV per Chip MLCC catalog (C02E): **2.5×Vr for Vr≤100 V**, **1.5×Vr for Vr>100 V**, 1–5 s test.

Capacitors: Digi-Key via partsfinder `DigiKeyClient` (+ jlcsearch LCSC where matched). Parser uses Digi-Key v4 `ParameterText`/`ValueText` (partsfinder’s legacy `_param_map` keys are empty on current API — client/search/cache still used).  
Inductors: Digi-Key Product Information API v4 keyword search (same OAuth), responses cached.

**BOM policy:** one MPN at the **design value**. Do not parallel identical nH/pF for current — that changes Leff/Ceff. Where Irms is short, upgrade family or parallel **n×L** / **C/n** branches (action items).

| ref | function | value | Vpk 3:1 | Irms 3:1 | Vpk o/s | MPN | rating | margin | fp change | Digi-Key PN | stock | LCSC |
|-----|----------|-------|---------|----------|---------|-----|--------|--------|-----------|-------------|-------|------|
| Lfeed_VHF_A | VCC2 choke VHF (series half) | 56 nH | — | 2.05 DC | — | 744912156 | 3 A, DCR 6.2 mΩ | See Corrections §1 | → WE-CAIR | 732-5641-1-ND | 2628 | — |
| Lfeed_VHF_B | VCC2 choke VHF (series half) | 56 nH | — | 2.05 DC | — | 744912156 | 3 A, DCR 6.2 mΩ | See Corrections §1 | → WE-CAIR | 732-5641-1-ND | 2628 | — |
| MVHF_C1 | VHF shunt | 180 pF | 7.8 | 0.93 | 10.3 | GQM2195C2A181JB12D | 100 V C0G | V/DWV OK; RF I est OK | → 0805 | 490-7181-1-ND | 5212 | — |
| MVHF_L1 | VHF series | 4.7 nH | 13.6 | 2.17 | 18.1 | 0402DC-4N7XGRW | 1.85 A, Q67 | **Irms short** (need 3.25 A) | → 0402 | 4652-0402DC-4N7XGRW-ND | 1513 | — |
| MVHF_C2 | VHF shunt | 180 pF | 17.7 | 2.12 | 23.6 | GQM2195C2A181JB12D | 100 V C0G | V OK; **RF I borderline** | → 0805 | 490-7181-1-ND | 5212 | — |
| MVHF_L2 | VHF series | 33 nH | 40.2 | 0.91 | 53.6 | 0603DC-33NXGRW | 1.55 A, Q74 | Irms OK | — | 4652-0603DC-33NXGRW-ND | 2008 | — |
| MVHF_C3 | VHF shunt | 20 pF | 41.1 | 0.55 | 54.8 | GQM1875C2E200JB12D | 250 V C0G | V/DWV/I OK | — | 490-GQM1875C2E200JB12DCT-ND | 6422 | C2304952 |
| MVHF_Cblk | VHF DC block | 30 pF | 23.7 | 0.47 | 31.6 | GQM1875C2E300GB12D | 250 V C0G | OK | — | 490-GQM1875C2E300GB12DCT-ND | 6168 | C2336884 |
| Lfeed_UHF | VCC2 choke UHF PA | 23 nH | — | 2.05 DC | — | AC2218SQ-23NG | 4.4 A, DCR 10 mΩ, SRF 2.6 GHz | EVB M14=Coilcraft 0908SQ 23 nH (not on DK); SQ equiv | → SQ 2218 | 118-AC2218SQ-23NGCT-ND | 375 | — |
| UHF_Csh1 | EVB shunt (pin, M12) | 33 pF | 18.9 | 1.35 | ~25 | 100A330JW150XT | 150 V porcelain | Pin-node RF I; EVB lists GRM 0402 family only | → 0505 | 478-100A330JW150XTCT-ND | 7486 | — |
| UHF_Csh1b | EVB shunt (M12A) | 2.0 pF | — | — | — | GJM1555C1H2R0BB01D | 50 V GJM | EVB GJM 2.0 pF 0402 | — | 490-8091-1-ND | 189987 | — |
| UHF_Lser | EVB series (pin, M18) | 2.2 nH | 21.8 | 2.42 | ~29 | LQW18AN2N2C80D | 3.2 A, ±0.2 nH | EVB LQW18AN 80; Irms need 3.63 A @1.5×3:1 | — | 490-14720-1-ND | 7896 | — |
| UHF_Csh2 | EVB shunt (M19) | 27 pF | 39.5 | 2.18 | ~53 | GJM1555C1H270FB01D | 50 V GJM | EVB GJM 27 pF; V/I tight vs stress | — | 490-16380-1-ND | 185880 | — |
| UHF_Cblk | EVB series (M23) | 100 pF | 2.8 | 0.57 | ~4 | GRM1555C1H101GA01D | 50 V GRM | EVB GRM 100 pF 0402 | — | 490-6188-1-ND | 751967 | — |
| UHF_Csh3 | EVB shunt (M20) | 1.8 pF | 38.7 | 0.14 | ~52 | GJM1555C1H1R8BB01D | 50 V GJM | EVB GJM 1.8 pF | — | 490-8089-1-ND | 90928 | — |
| IN_sel | Input select | PE42820 | — | low-P | — | PE42820B-X | 50 Ω SPDT | Low-power TX_in | QFN-32 | 1046-1104-1-ND | 6185 | — |
| OUT_comb | Output combine | PE42820 | — | ~0.35 A | — | PE42820B-X | 50 Ω SPDT | Before U3 @ 50 Ω | QFN-32 | 1046-1104-1-ND | 6185 | — |
| C15 | VHF filt shunt | 33 pF | 31.8 | 0.70 | 42.5 | GQM1875C2E330JB12D | 250 V | OK | — | 490-5901-1-ND | 35490 | C913596 |
| L5 | VHF trap L | 36 nH | 42.8 | 0.89 | 57.0 | 0603DC-36NXGRW | 1.49 A, Q79 | OK | — | 2457-0603DC-36NXGRW-ND | 2626 | — |
| C16 | VHF trap C | 2.7 pF | 42.8 | 0.89 | 57.0 | GQM1875C2E2R7BB12D | 250 V | OK | — | 490-11258-1-ND | 82121 | C2178971 |
| C17 | VHF filt shunt | 75 pF | 26.3 | 1.31 | 35.0 | GQM1875C2E750FB12D | 250 V | **RF I short** vs est 1.5 A | — | 490-GQM1875C2E750FB12DCT-ND | 7174 | C17688280 |
| L6 | VHF trap L | 22 nH | 37.5 | 1.28 | 50.0 | 0603DC-22NXGRW | 1.75 A, Q88 | **Irms 1.75 < need 1.92** | — | 2457-0603DC-22NXGRW-ND | 5535 | — |
| C18 | VHF trap C | 12 pF | 37.5 | 1.28 | 50.0 | GQM1875C2E120JB12D | 250 V | RF I borderline | — | 490-GQM1875C2E120JB12DCT-ND | 15845 | C913584 |
| C19 | VHF filt shunt | 68 pF | 23.4 | 1.06 | 31.2 | GQM1875C2E680JB12D | 250 V | RF I borderline | — | 490-7177-1-ND | 6142 | — |
| L7 | VHF trap L | 24 nH | 37.2 | 1.14 | 49.6 | 0603CS-24NXGRW | 0.70 A, Q36 | **Irms short** (need 1.71 A); design was 24.5 nH | — | 2457-0603CS-24NXGRW-ND | 6116 | — |
| C20 | VHF trap C | 15 pF | 37.2 | 1.14 | 49.6 | GQM1875C2E150JB12D | 250 V | RF I borderline | — | 490-14794-1-ND | 11180 | C2181572 |
| C21 | VHF filt shunt | 27 pF | 33.5 | 0.60 | 44.7 | 600S270JT250XT4K | 250 V C0G | OK (Kyocera 600S) | — | 478-600S270JT250XT4KCT-ND | 71096 | — |

CSV for partsfinder apply: [`PCB/analysis/results/proposed_parts.csv`](../PCB/analysis/results/proposed_parts.csv).

---

## 5. Real-part re-simulation

Vendor Touchstone files are not available unattended (Murata SimSurfing; Coilcraft Model Library). Re-sim used datasheet Q @ freq for inductors, Q≈500 for RF C0G/porcelain, design values, n=1.

| Check | Result |
|-------|--------|
| VHF match flatness / RL | **0.10 dB pp / 14.3 dB** — pass |
| UHF match flatness / RL | **0.05 dB pp / 18.6 dB** — pass |
| VHF filter IL (130–175) | mean **0.82 dB**, max **1.37 dB** |
| Parts pushing electrical response OOS | **None** (with single design-value MPNs) |

![Real-part resim](img/pa_match_real_parts.png)

Notes under `PCB/analysis/models/vendor/<MPN>/DOWNLOAD_NOTE.txt` where S2P must be pulled manually.

Irms **rating** shortfalls (MVHF_L1, L6, L7, some shunt caps) do **not** appear in the small-signal match/filter curves; they are reliability/thermal limits under 5 W / 3:1.

---

## 6. Action items

1. **Confirm Ropt** with Guerrilla RF (DS Note 2) or load-pull; replace series R+L if needed and re-optimize Design B.
2. **Apply capacitors** with partsfinder from `proposed_parts.csv` (do not commit API keys).
3. **MVHF_L1 current:** find ≥3.3 A @ 4.7 nH (air-core / larger spring) or parallel **2× ~9.4 nH** (not 2× 4.7 nH).
4. **L7 current:** replace 0603CS-24 (0.7 A) with a ≥1.7 A wirewound (0603DC-class if a 24 nH SKU appears, or Midi/Mini spring); keep 24 nH (design had 24.5 nH).
5. **L6:** 1.75 A vs need 1.92 A — confirm Coilcraft temp rise at 5 W / 3:1 or step up family.
6. **Shunt RF current:** confirm Murata SimSurfing / ATC 100B / Kyocera 600S Irms at band for MVHF_C2, MUHF_C2, C17–C20; upgrade or use C/n parallels if short.
7. **Footprints:** MVHF_C1/C2 → 0805; MUHF_C1 → 1111 ATC; MVHF_L1 → 0402 — layout clearance for Design B + PE42820.
8. **Download S2P** from SimSurfing / Coilcraft / ATC and drop into `PCB/analysis/models/vendor/`, then re-run `resim_pa_parts.py`.
9. **PE42820:** enforce PA-off before band switch in firmware/sequencing.
10. **Choke SRF:** 0603CS-R10 SRF 1.4 GHz is slightly under a strict 1.5 GHz filter rule but adequate as a VCC choke (3×150 MHz); monitor UHF common-mode if needed.

---

## Corrections

### 1. PA collector (VCC2) feed choke — DC current sizing

GRF5604DS (450–470 MHz tune, VCC = 5 V, POUT = 38 dBm ≈ 6.3 W): **ICC = 2050 mA typ** (ICC1+ICC2, RF applied). Quiescent ICCQ = 247 mA is not the sizing case.

VCC2 is applied to RF_OUT through the RF choke (DS pin note). Through that choke:

| Quantity | Value |
|----------|-------|
| I_DC | **2.05 A** |
| I_RF (shunt choke, X_L≈94 Ω @ 150 MHz, Vpk≈√(2·6·1.24)≈3.9 V) | **≈ 0.03 A rms** |
| I_rated min | **1.25 × 2.05 = 2.56 A** |
| DCR max for &lt; 0.1 V drop @ 2.05 A | **&lt; 48.8 mΩ** |
| L target | Design B Lf = 100 nH |
| SRF min | **≥ 1.5 GHz** |

No single Digi-Key stock 100 nH part met I ≥ 2.56 A, DCR &lt; 49 mΩ, and SRF ≥ 1.5 GHz together (WE-CAIR 100 nH is 1.7 A / 1.2 GHz; power-inductor 100 nH parts have SRF ≪ 1 GHz).

**Selected (replaces 0603CS-R10XGRW):** two Würth **744912156** (56 nH, 3 A, DCR 6.2 mΩ, SRF 1.5 GHz) **in series** → Leff ≈ **112 nH**, Irms = 3 A, DCR = 12.4 mΩ → Vdrop ≈ **25 mV** @ 2.05 A. Digi-Key **732-5641-1-ND**. CSV refs **`Lfeed_VHF_A`** / **`Lfeed_VHF_B`** (one MPN each).

### 2. Design B PE42820 location — not viable → Design C

Design B places the band switch on the **PA pin side** of the per-band ladders (one SPDT / PE42820 pair selecting VHF vs UHF match):

```
GRF5604 RF_OUT/VCC2 ──┬── Lfeed to VCC2
                      │
                      ├── PE42820 RF1 ── VHF match ── 50 Ω ── (filters / U3)
                      └── PE42820 RF2 ── UHF match ── 50 Ω ──
```

At that node (conjugate of EVB Z_pin / series R+L model @ ~6 W):

| | VHF ~150 MHz | UHF ~460 MHz |
|--|--|--|
| Z looking into match (≈ Z_opt) | ~1.2 + jωL ≈ **1.2 + j1.2 Ω** | **~1.2 + j3.6 Ω** |
| I_rms ≈ √(P/Re{Z}) @ 6 W | **~2.2 A** | **~2.2 A** |
| PE42820 environment | 50 Ω SPDT; CW rating ~45.5 dBm ⇒ I_rms ≈ 0.84 A in 50 Ω | |

The switch is **not** a ~50 Ω point. Impedance is ~1–4 Ω with ~2.2 A rms — outside PE42820’s 50 Ω / current class. **Design B is not viable** with PE42820 at the pin.

### Design C (recommended replacement)

Two GRF5604s (one per band), each with its own match to 50 Ω; **low-power input** select; **50 Ω output** combine with PE42820 **before U3**.

```
TX_in (low power)
   └── PE42820_IN ──┬── GRF5604_VHF ── VHF match ── 50 Ω ──┐
                    └── GRF5604_UHF ── EVB match ── 50 Ω ──┼── PE42820_OUT (RFC) ── U3 ── filters/antenna
```

At PE42820_OUT: **Z ≈ 50 Ω**, I_rms @ 5–6 W ≈ **0.32–0.35 A** (within PE42820 CW rating). Hot-switch rule still applies (PA off before CTRL change). Only one PA enabled at a time.

**UHF PA match** — EVB BOM (GRF5604DS 450–470 tune). Full MPNs only where the DS lists them; else Digi-Key pick from the stated family, with **3:1 / open-short stress** (forced 5 W @ 460 MHz) for pin-node parts. EVB: M14 Coilcraft 0908SQ 23 nH (not on Digi-Key → Bourns AC2218SQ-23NG); M12 GRM 33 pF family only → **100A330JW150XT** (pin RF I ≥2 A); M12A/M19/M20 GJM and M23 GRM as below; M18 **LQW18AN2N2C80D** (LQW18AN 80).

**VHF PA match** — Design B VHF ladder; choke = `Lfeed_VHF_A`+`Lfeed_VHF_B`.

| Ref (Design C) | Function | Value | MPN | Digi-Key PN | Notes |
|----------------|----------|-------|-----|-------------|-------|
| Lfeed_VHF_A | VCC2 choke VHF | 56 nH | 744912156 | 732-5641-1-ND | Series with _B; §1 |
| Lfeed_VHF_B | VCC2 choke VHF | 56 nH | 744912156 | 732-5641-1-ND | Series with _A; §1 |
| Lfeed_UHF | VCC2 choke UHF | 23 nH | AC2218SQ-23NG | 118-AC2218SQ-23NGCT-ND | EVB M14 0908SQ; 4.4 A / SRF 2.6 GHz |
| UHF_Csh1 | EVB M12 shunt | 33 pF | 100A330JW150XT | 478-100A330JW150XTCT-ND | Pin node; stress Irms_3:1≈1.35 A |
| UHF_Csh1b | EVB M12A | 2.0 pF | GJM1555C1H2R0BB01D | 490-8091-1-ND | EVB GJM 2.0 pF |
| UHF_Lser | EVB M18 series | 2.2 nH | LQW18AN2N2C80D | 490-14720-1-ND | EVB LQW18AN 80; pin ~2.4 A |
| UHF_Csh2 | EVB M19 shunt | 27 pF | GJM1555C1H270FB01D | 490-16380-1-ND | EVB GJM 27 pF |
| UHF_Cblk | EVB M23 series | 100 pF | GRM1555C1H101GA01D | 490-6188-1-ND | EVB GRM 100 pF |
| UHF_Csh3 | EVB M20 shunt | 1.8 pF | GJM1555C1H1R8BB01D | 490-8089-1-ND | EVB GJM 1.8 pF |
| VHF_* | VHF match | as §3/§4 | as §4 | as §4 | MVHF_* rows |
| OUT_comb | Output combine | PE42820 | PE42820B-X | 1046-1104-1-ND | 50 Ω before U3 |
| IN_sel | Input select | PE42820 | PE42820B-X | 1046-1104-1-ND | Low-power side |

Enable only the active-band GRF5604 (VSHDN / VEN); keep the unused PA off so its match does not load the combiner.

### Design C schematic refs (KiCad)

| Role | Ref | Sheet |
|------|-----|-------|
| UHF GRF5604 | U1 | RF-power |
| VHF GRF5604 | U2 | RF-power-vhf |
| IN_sel PE42820 | U4 | rfswitch |
| T/R PE42820 | U5 | rfswitch |
| Filter band PE42820 | U6 | rfswitch |
| OUT_comb PE42820 | U7 | rfswitch |

Ordering BOM (includes Heimdall U11 — **not in production**): [bom.md](bom.md).
