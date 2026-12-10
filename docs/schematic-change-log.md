# Schematic change log — Design C dual GRF5604

Branch: `design-c-dual-pa`  
Baseline: `acd9dc8` (pre-Design C)  
Date: 2026-12-10

## Tools / versions

- `kicad-cli` 10.0.8 (Eeschema 10.0.8)
- Schematic format 20260306
- Edits: surgical s-expression (sexpdata round-trip rejected — shrinks files)
- IPC / kicad-python: not used (`kipy` not installable in this environment)

## Control / backplane

| Signal | J2 pin | Notes |
|--------|--------|-------|
| `BAND_SEL` | **C11** | New; drives U4, U11 (IN_sel), U12 (OUT_comb) CTRL |
| `RF_PA_ENABLE_VHF` | **C12** | New; VHF PA enable |
| `RF_PA_ENABLE_UHF` | (global only) | Renamed from `RF_PA_ENABLE`; not on J2 previously |
| `TR_SW` | C3 | U3 T/R only (U4 removed from this net) |

PE42820 polarity: CTRL=H → RFC–RF1. UHF wired to RF1 on U4 / IN_sel / OUT_comb.

## Sheet / topology changes

1. **RF-power.kicad_sch (U1 UHF)** — EVB output match; output net `PA_UHF_OUT`; input `PA_UHF_IN`; enable `RF_PA_ENABLE_UHF`; can **SH3**.
2. **RF-power-vhf.kicad_sch (U10 VHF)** — new sheet; Design C VHF match; `PA_VHF_IN` / `PA_VHF_OUT`; `RF_PA_ENABLE_VHF`; can **SH4**; note “VHF input match TBD – ask Guerrilla RF”.
3. **rfswitch.kicad_sch** — **U11** IN_sel, **U12** OUT_comb (PE42820 + same local wiring as U3/U4); U4 CTRL → `BAND_SEL`; UHF↔VHF pin swap for UHF→RF1; can **SH5**.
4. **buspower.kicad_sch** — `BAND_SEL` @ C11, `RF_PA_ENABLE_VHF` @ C12.
5. **sdr-repeater.kicad_sch** — hierarchical sheet “RF power amp VHF”.
6. **swrfilters.kicad_sch** — L6/L7 Value kept; `TODO` = Irms short (MPNs not applied).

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
| IN_sel | U11 | rfswitch |
| OUT_comb | U12 | rfswitch |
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

## ERC

- Baseline errors: **28**
- Design C errors: **28** (no new errors)
- Warnings: pre-existing lib/isolated-label noise; sheet numbering warning may appear until pages are re-annotated in the UI
- PDF: `docs/img/design-c-schematic.pdf`

## Netlist summary (intended)

| Net | Connection |
|-----|------------|
| `RF_OUT` | RFIC U8 → U11 RFC (IN_sel) |
| `PA_UHF_IN` | U11 RF1 → U1 input |
| `PA_VHF_IN` | U11 RF2 → U10 input |
| `PA_UHF_OUT` | U1 EVB match → U12 RF1 |
| `PA_VHF_OUT` | U10 VHF match → U12 RF2 |
| `RF1` | U12 RFC → U3 RF1 |
| `BAND_SEL` | J2-C11, U4, U11, U12 |
| `TR_SW` | J2-C3, U3 only |
| `UHF` / `VHF` | U4 RF1 / RF2 (UHF on RF1) |

Removed: `RF_PA_ENABLE` (renamed), unconnected J2-C11/C12.

## Open items

- Footprints: ATC 0505, WE-CAIR 744912156 (SnapEDA)
- VHF input match TBD — Guerrilla RF
- Irms-short inductors: L6, L7, L14 (MVHF_L1) — Value + TODO only
- Confirm AC2218SQ / LQW18AN current vs 3:1 stress
- Confirm Ropt with Guerrilla RF (DS Note 2)
- Hot-switch: PA off before `BAND_SEL` change (firmware)
- PCB not updated (schematic only; run “Update PCB from Schematic” locally)
