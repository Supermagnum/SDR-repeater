# RF signal flow (module)

Electrical RF path on the SDR repeater RF module, starting at **U12 (Heimdall X1)**.

Source of truth for connectivity: `PCB/sdr-repeater/sdr-repeater.net` (KiCad netlist). Placement and routing details: [layout-notes.md](layout-notes.md). Switch/filter part survey: [rf-switches-and-filters.md](rf-switches-and-filters.md).

Reference designators match the live schematic (Design C): U5–U8 = PE42820, U4 = GALI-6+, U10/U11 = PE4312, U12 = Heimdall, U1/U2 = GRF5604, U3 = RDC-20-52-10W+, FL1 = LFCN-490+.

---

## Overview

Heimdall has separate RF ports:

| Direction | U12 pin | Net | Role |
|-----------|---------|-----|------|
| TX out | 30 `RF_OP` | `RF_OUT` | Transmit into IN_sel / optional driver |
| RX in | 27 `RF_IN` | `RF_RFIC` | Receive from dual DSA |

Antenna I/O is **J1** (N-type) on net `RF-antenna`, via directional coupler **U3**.

```mermaid
flowchart LR
  U12["U12 Heimdall"]
  SW["U5–U8 PE42820<br/>IN_sel / OUT_comb / T/R / band"]
  PA["U1 UHF / U2 VHF<br/>GRF5604"]
  FILT["FL1 UHF LPF<br/>L11–L13 VHF LPF"]
  U3["U3 RDC coupler"]
  J1["J1 antenna"]
  DSA["U10 / U11 PE4312"]

  U12 -->|TX RF_OUT| SW
  SW --> PA
  PA --> SW
  SW --> FILT
  FILT --> U3
  U3 --> J1
  J1 -->|RX| U3
  U3 --> FILT
  FILT --> SW
  SW --> DSA
  DSA -->|RF_RFIC| U12
```

---

## Transmit path (U12 to antenna)

Default path uses bypass **R17** (0 Ohm) into **U5** RFC. Optional **U4** (GALI-6+) is fitted only if Heimdall TX drive is too low; then remove the bypass and inject via **R16** (see `rfswitch.kicad_sch` note).

```mermaid
flowchart TD
  U12["U12 Heimdall<br/>RF_OP pin 30"]
  R17["R17 0 Ohm bypass"]
  U4["U4 GALI-6+<br/>optional DNP driver"]
  U5["U5 PE42820<br/>IN_sel"]
  U1["U1 GRF5604<br/>UHF PA"]
  U2["U2 GRF5604<br/>VHF PA"]
  U8["U8 PE42820<br/>OUT_comb"]
  U6["U6 PE42820<br/>T/R"]
  U7["U7 PE42820<br/>band"]
  FL1["FL1 LFCN-490+<br/>UHF LPF"]
  LPF["L11–L13<br/>VHF LPF"]
  U3["U3 RDC coupler"]
  J1["J1 N-connector"]

  U12 -->|"RF_OUT"| R17
  U12 -.->|"optional"| U4
  R17 -->|"Net-(U5-RFC)"| U5
  U4 -.->|"R16 when fitted"| U5
  U5 -->|"PA_UHF_IN"| U1
  U5 -->|"PA_VHF_IN"| U2
  U1 -->|"PA_UHF_OUT"| U8
  U2 -->|"PA_VHF_OUT"| U8
  U8 -->|"RF1"| U6
  U6 -->|"RFC"| U7
  U7 -->|"UHF"| FL1
  U7 -->|"VHF"| LPF
  FL1 -->|"VHF/UHF-OUT"| U3
  LPF -->|"VHF/UHF-OUT"| U3
  U3 -->|"RF-antenna"| J1
```

### TX hop table

| Hop | From | Net | To |
|-----|------|-----|----|
| 1 | U12.RF_OP | `RF_OUT` | R17 (R15 also on this net for optional pad network) |
| 2 | R17 | `Net-(U5-RFC)` | U5.RFC |
| 2b | U4 (optional) | via R16 | U5.RFC (remove R17) |
| 3a | U5.RF1 | `PA_UHF_IN` | C1 / match / U1 |
| 3b | U5.RF2 | `PA_VHF_IN` | C15 / match / U2 |
| 4a | U1 RFOUT | `PA_UHF_OUT` | U8.RF2 |
| 4b | U2 RFOUT | `PA_VHF_OUT` | U8.RF1 |
| 5 | U8.RFC | `RF1` | U6.RF1 |
| 6 | U6.RFC | `RFC` | U7.RFC |
| 7a | U7.RF2 | `UHF` | FL1 |
| 7b | U7.RF1 | `VHF` | L11–L13 LPF |
| 8 | filters | `VHF/UHF-OUT` | U3.IN |
| 9 | U3.OUT | `RF-antenna` | J1 |

Linear string (default bypass):

`U12 → R17 → U5 → (U1 | U2) → U8 → U6 → U7 → (FL1 | VHF LPF) → U3 → J1`

---

## Receive path (antenna to U12)

RX reuses the antenna-side switches and filters, then leaves the T/R switch on **RF2** into the dual DSA and RX match.

```mermaid
flowchart TD
  J1["J1 N-connector"]
  U3["U3 RDC coupler"]
  FILT["FL1 / L11–L13<br/>band filters"]
  U7["U7 PE42820<br/>band"]
  U6["U6 PE42820<br/>T/R"]
  C12["C12"]
  U10["U10 PE4312<br/>DSA"]
  U11["U11 PE4312<br/>DSA"]
  L16["L16 / L15<br/>RX match"]
  U12["U12 Heimdall<br/>RF_IN pin 27"]

  J1 -->|"RF-antenna"| U3
  U3 -->|"VHF/UHF-OUT"| FILT
  FILT -->|"UHF or VHF"| U7
  U7 -->|"RFC"| U6
  U6 -->|"RF2"| C12
  C12 -->|"RF_IN"| U10
  U10 -->|"RF_ATT"| U11
  U11 -->|"RF_IN_ATT"| L16
  L16 -->|"RF_RFIC"| U12
```

### RX hop table

| Hop | From | Net | To |
|-----|------|-----|----|
| 1 | J1 | `RF-antenna` | U3.OUT |
| 2 | U3.IN | `VHF/UHF-OUT` | FL1 or VHF LPF |
| 3 | filters | `UHF` / `VHF` | U7 band ports |
| 4 | U7.RFC | `RFC` | U6.RFC |
| 5 | U6.RF2 | `RF2` | C12 |
| 6 | C12 | `RF_IN` | U10.RF1 |
| 7 | U10.RF2 | `RF_ATT` | U11.RF1 |
| 8 | U11.RF2 | `RF_IN_ATT` | L16 |
| 9 | L16 / L15 | `RF_RFIC` | U12.RF_IN |

Linear string:

`J1 → U3 → (FL1 | VHF LPF) → U7 → U6 → C12 → U10 → U11 → L16 → U12`

SWR sense leaves U3 on `Forward_vswr` / `Reverse_vswr` (not on the through path to U12).

---

## Switch roles

| Ref | Function | Control (typical) |
|-----|----------|-------------------|
| U5 | IN_sel: TX into UHF or VHF PA | `BAND_SEL` |
| U8 | OUT_comb: combine PA outs toward T/R | `BAND_SEL` |
| U6 | T/R: antenna side vs RX DSA | `TR_SW` |
| U7 | Band: UHF FL1 vs VHF LPF | `BAND_SEL` |

---

## Related nets (named RF)

| Net | Role |
|-----|------|
| `RF_OUT` | U12 TX out |
| `RF_RFIC` | U12 RX in |
| `PA_UHF_IN` / `PA_UHF_OUT` | UHF PA ports |
| `PA_VHF_IN` / `PA_VHF_OUT` | VHF PA ports |
| `RF1` | U8 RFC to U6 RF1 (TX toward antenna) |
| `RF2` | U6 RF2 to C12 (RX toward DSA) |
| `RFC` | U6–U7 common |
| `UHF` / `VHF` | Band legs after U7 |
| `VHF/UHF-OUT` | Combined filter output into coupler |
| `RF-antenna` | Coupler to J1 |
| `RF_IN` / `RF_ATT` / `RF_IN_ATT` | RX DSA chain |

---

## Maintenance

If the schematic RF chain changes, regenerate or hand-update this file from `sdr-repeater.net` and keep the hop tables aligned with [layout-notes.md](layout-notes.md) signal-flow order.
