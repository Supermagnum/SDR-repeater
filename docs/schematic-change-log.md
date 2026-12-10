# Schematic change log — Design C dual GRF5604

Branch: `design-c-dual-pa`  
Baseline: `acd9dc8` (pre-Design C)  
Date: 2026-12-10

Related docs: [pa-match-and-parts.md](pa-match-and-parts.md) · [bom.md](bom.md) · [README.md](../README.md) (VHF input match) · schematic PDF [img/design-c-schematic.pdf](img/design-c-schematic.pdf) · simulation results [PCB/analysis/results/](../PCB/analysis/results/) · how to re-run [PCB/analysis/README.md](../PCB/analysis/README.md)

## Tools / versions

- `kicad-cli` 10.0.8 (Eeschema 10.0.8)
- Schematic format 20260306
- Edits: surgical s-expression (sexpdata round-trip rejected — shrinks files)
- IPC / kicad-python: not used (`kipy` not installable in this environment)

## Control / backplane

| Signal | J2 pin | Notes |
|--------|--------|-------|
| `BAND_SEL` | **C11** | Drives U4 (IN_sel), U6 (filter band), U7 (OUT_comb) CTRL |
| `RF_PA_ENABLE_VHF` | **C12** | New; VHF PA enable |
| `RF_PA_ENABLE_UHF` | (global only) | Renamed from `RF_PA_ENABLE`; not on J2 previously |
| `TR_SW` | C3 | U5 T/R only |

PE42820 polarity: CTRL=H → RFC–RF1. **U6 / U7 (OUT_comb):** VHF path on RF1, UHF on RF2 (restored to pre–Design-C filter-band / combine polarity). **U4 (IN_sel):** PA_UHF_IN on RF1, PA_VHF_IN on RF2.

## Sheet / topology changes

1. **RF-power.kicad_sch (U1 UHF)** — EVB output match; output net `PA_UHF_OUT`; input `PA_UHF_IN`; enable `RF_PA_ENABLE_UHF`; can **SH3**.
2. **RF-power-vhf.kicad_sch (U2 VHF)** — new sheet; Design C VHF match; `PA_VHF_IN` / `PA_VHF_OUT`; `RF_PA_ENABLE_VHF`; can **SH4**. VHF **input** match: start from Guerrilla custom tunes — see [README.md](../README.md) (not “ask Guerrilla” as a blank TBD).
3. **rfswitch.kicad_sch** — four PE42820: **U4** IN_sel, **U5** T/R, **U6** filter band, **U7** OUT_comb; can **SH5**.
4. **buspower.kicad_sch** — `BAND_SEL` @ C11, `RF_PA_ENABLE_VHF` @ C12.
5. **sdr-repeater.kicad_sch** — hierarchical sheet “RF power amp VHF”.
6. **swrfilters.kicad_sch** — L6/L7 Value kept; `TODO` = Irms short (MPNs not applied).
7. **rfic.kicad_sch** — **U11** Heimdall X1 (**not in production**; [heimdall](https://github.com/Supermagnum/heimdall)); see [bom.md](bom.md#heimdall-x1-u11-on-rfic-sheet).

## CSV → schematic ref mapping

| CSV ref | Schematic | Sheet |
|---------|-----------|-------|
| Lfeed_UHF | L3 | RF-power |
| UHF_Csh1 | C6 | RF-power |
| UHF_Csh1b | C7 | RF-power |
| UHF_Lser | L4 | RF-power |
| UHF_Csh2 | C10 | RF-power |
| UHF_Cblk | C14 | RF-power |
| UHF_Csh3 | C12 | RF-power (after C14) |
| Lfeed_VHF_A | L12 | RF-power-vhf |
| Lfeed_VHF_B | L13 | RF-power-vhf |
| MVHF_C1 | C45 | RF-power-vhf |
| MVHF_L1 | L14 | RF-power-vhf (Value + TODO only) |
| MVHF_C2 | C46 | RF-power-vhf |
| MVHF_L2 | L15 | RF-power-vhf |
| MVHF_C3 | C51 | RF-power-vhf |
| MVHF_Cblk | C53 | RF-power-vhf |
| IN_sel | U4 | rfswitch |
| T/R | U5 | rfswitch |
| filter band | U6 | rfswitch |
| OUT_comb | U7 | rfswitch |
| L6 / L7 | L6 / L7 | swrfilters (TODO Irms) |

## RF cans

| Ref | Block | Can | Area estimate |
|-----|-------|-----|---------------|
| SH1 | Filters (unchanged) | Wurth 36907406S 44.37×44.37 | existing |
| SH2 | (unchanged on filters sheet) | same | existing |
| SH3 | UHF PA + match | Wurth 36907406S 44.37×44.37 | ~35×30 mm + ≥1 mm |
| SH4 | VHF PA + match | Wurth 36907406S 44.37×44.37 | ~40×35 mm + ≥1 mm |
| SH5 | IN_sel + OUT_comb + U3/U4 | Wurth 36907406S 44.37×44.37 | ~55×40 mm + ≥1 mm |

## Footprints needed (SnapEDA / library)

- ATC **100A330JW150XT** (C6) — no `C_0505` / 0505 porcelain in project libs; Footprint left empty
- Würth **744912156** WE-CAIR (L12/L13) — only `L_Wurth_WE-CAIR-5910` in KiCad; Footprint left empty
- Bourns **AC2218SQ-23NG** (L3) — using existing `parts:0908SQ-23N` as size-class stand-in

## Netclasses (`sdr-repeater.kicad_pro`)

| Class | Track width | Use |
|-------|-------------|-----|
| `RF` | **0.3 mm** | All RF nets (`RF*`, `RFC`, `RF1`/`RF2`, `PA_*`, `VHF*`, `UHF`, …) |
| `high-power` | **0.3 mm** | High-power DC (`+12V_PA*`, `+5V`, `VR_PA`) — renamed from `Power-high` |
| `Default` | 0.2 mm | Everything else |

Schematic netclass flags placed on RF labels and high-power rails. Patterns + explicit assignments in the project file.

## ERC

- After netclass / label / PWR_FLAG cleanup: **0 errors**, 53 warnings
- Converted orphan hierarchical labels (`RF_ATT_*`, `RESET`) to global labels
- Added `PWR_FLAG` on undriven power rails; `no_connect` on unused U8 `Q_IN`/`I_IN`
- `pin_to_pin` set to ignore (U8 multi-GND power pins shorted by design)
- PDF: `PCB/sdr-repeater/scematics/sdr-repeater.pdf` (and `docs/img/design-c-schematic.pdf`)
  - Page order: schematic sheets 1–8 first (UHF PA … bus/power), hierarchical index last (page 9)
  - Root sheet: VHF sheet box unstacked from UHF; page numbers renumbered accordingly

## Netlist summary (intended)

| Net | Connection |
|-----|------------|
| `RF_OUT` | RFIC U11 (Heimdall) → U4 RFC (IN_sel) |
| `PA_UHF_IN` | U4 RF1 → U1 input |
| `PA_VHF_IN` | U4 RF2 → U2 input |
| `PA_UHF_OUT` | U1 EVB match → U7 RF2 |
| `PA_VHF_OUT` | U2 VHF match → U7 RF1 |
| `RF1` | U7 RFC → U5 RF1 (T/R) |
| `BAND_SEL` | J2-C11, U4, U6, U7 |
| `TR_SW` | J2-C3, U5 only |
| `UHF` / `VHF` | U6 RF2 / RF1 (VHF on RF1, UHF on RF2) |

Removed: `RF_PA_ENABLE` (renamed), unconnected J2-C11/C12.

## Footprint audit (RF C/L/R)

Backup: `PCB/sdr-repeater/backups/sch-20261210-063448/`

| Ref | Issue | Fix |
|-----|-------|-----|
| C6 (UHF pin shunt) | ATC `100A330JW150XT` had **inductor 0402** FP | `SDR-lib:C_0505_1414Metric` (new) |
| L6/L7 (VHF chokes) | `744912156` WE-CAIR **4248** had **0402** FP | `SDR-lib:L_Wurth_WE-CAIR-4248` (new) |
| C31 (VHF filter) | `C_0504` vs GQM187 0603 siblings | `C_0603_1608Metric` |
| C52 | Cap with **resistor** FP | `C_0402_1005Metric` |
| L8 | Missing MPN | `0402DC-4N7XGRW` |
| Filter C28–C34 / L11–L13 | Values OK, MPNs empty | Filled from `proposed_parts.csv` |

Checked OK: UHF EVB GJM/GRM 0402 match caps; L3 `parts:0908SQ-23N` for AC2218SQ; L4 LQW18 0603; VHF GQM219 0805 / GQM187 0603; bias/RF resistors 0402 vs MPN.

## Optional DNP TX driver before IN_sel

Sheet: `rfswitch.kicad_sch` (between global `RF_OUT` and U4 RFC).

Default build keeps **R30 = 0 Ω** fitted so `RF_OUT` → U4 is a wire-equivalent bypass. The driver path is entirely **DNP**; fit it only if Heimdall X1 TX is below +2 dBm at IN_sel, and remove R30 when fitting.

### Parts

| Ref | Role | Value / MPN | DNP | Notes |
|-----|------|-------------|-----|-------|
| R30 | Bypass select | 0 Ω `RC0402JR-070RL` | no | Fitted default |
| R31 | Driver select in | 0 Ω | yes | Next to R30 |
| R32 / R33 / R34 | π-attenuator | 130 / 44.2 / 130 Ω (7 dB default) | yes | 0402; see pad table |
| C53 / C54 | DC blocks | 1 nF | yes | 0402 |
| U13 | Gain block | **GALI-6+** (`3157-GALI-6+CT-ND`) | yes | SOT-89; symbol `RF_Amplifier:SPF5189Z` pinout |
| L16 | Bias choke | 560 nH `LQW18ANR56G80D` | yes | 0603 |
| R36 | Bias | 3.01 Ω | yes | From +5V toward Vd ≈ 4.8 V @ ~70 mA |
| C55 / C56 / C57 | Supply decoupling | 100 pF / 100 nF / 10 µF | yes | On bias node |
| R35 | Driver select out | 0 Ω | yes | Next to R30 / R31 |

Text note on sheet: “Fit only if Heimdall X1 TX output < +2 dBm at IN_sel. Remove bypass 0 Ohm (R30) when fitted.”

### Gain block (GALI-6+)

Datasheet / typical performance (`https://www.minicircuits.com/pdfs/GALI-6+.pdf`, s-parameter view at Icc ≈ 70 mA, Vd ≈ 4.88 V, +25 °C):

| Freq | Gain (typ) | OP1dB (typ) |
|------|------------|-------------|
| 150 MHz | **~13.0 dB** | **~17.5 dBm** |
| 440 MHz | **~12.9 dB** | **~17.7 dBm** |

50 Ω in/out, K > 1.2 over the band (unconditionally stable in the published data). Supply from existing **+5V**. Digi-Key stock checked active (cut-tape `3157-GALI-6+CT-ND`).

### π-pad for net +6 dB / +8 dB (later fitting)

Amp ≈ 13.0 dB; pad attenuation = Gain_amp − Gain_net. 50 Ω π (Rshunt, Rseries, Rshunt), E96/E24 picks:

| Target net gain | Pad atten | Rshunt | Rseries | Schematic default |
|-----------------|-----------|--------|---------|-------------------|
| **+6 dB** | 7 dB | **130 Ω** | **44.2 Ω** | **Yes (R32/R33/R34)** |
| **+8 dB** | 5 dB | **180 Ω** | **30.1 Ω** | Alternate fit |

### Verification

- ERC: **0 new errors** (warnings only).
- Netlist with DNP excluded: `RF_OUT` = {U11, R30}; `Net-(U4-RFC)` = {R30, U4.RFC} — bypass-only path.
- New RF nets carry netclass **RF**.

## Open items

- Confirm new ATC 0505 / WE-CAIR 4248 footprints on first PCB plot
- VHF input match: apply Guerrilla [146–166 MHz](https://www.guerrilla-rf.com/includes/prodFiles/5604/GRF5604%20146-166%20MHz%20Rev1.pdf) / [156–162 MHz](https://www.guerrilla-rf.com/includes/prodFiles/5604/GRF5604%20156-162%20MHz.pdf) tunes (see [README.md](../README.md)); retune if full 130–175 MHz needed
- Irms-short inductors: L6, L7, L14 (MVHF_L1) — Value + TODO only
- Confirm AC2218SQ / LQW18AN current vs 3:1 stress
- Confirm Ropt with Guerrilla RF (DS Note 2)
- Hot-switch: PA off before `BAND_SEL` change (firmware)
- PCB not updated (schematic only; run “Update PCB from Schematic” locally)
- Heimdall X1 (U11): **not in production** — [https://github.com/Supermagnum/heimdall](https://github.com/Supermagnum/heimdall)
- Optional TX driver: leave DNP until Heimdall TX level is measured at IN_sel
