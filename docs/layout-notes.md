# RF module layout notes (`layout-v1`)

Branch: `layout-v1` (from `design-c-dual-pa`).  
KiCad project: `PCB/sdr-repeater/`.

**Phase status:** RF_50 **option (b)** confirmed. Routing **reset** after can reassignment (see §Placement / §Routing); do not treat prior Phase 2 copper as current.

## Tools / versions

| Tool | Version / path |
|------|----------------|
| `kicad-cli` | 10.0.8 |
| pcbnew | `/usr/bin/pcbnew` (KiCad 10) |
| `kicad-python` (`kipy`) | 0.9.3 (installed for this work; IPC not required for Phase 1 file edits) |
| via-fence plugin | present under `~/.local/share/kicad/10.0/3rdparty/.../via_fence_generator` (Phase 2) |

Schematics were **not** edited. Footprints were **moved/rotated only** (UUID / hierarchical `path` unchanged). Locked: SH1–SH4, J1, J2, J3, **FB4–FB9**, board outline.

## Corrections (post–manual FB edit)

1. Reloaded PCB from disk; committed `manual: ferrite bead placement`; **FB4–FB9 locked** (not moved again).
2. JP1 placed next to U13 (WP jumper); C47–C52 placed near the FB/+rail area (not on JP1).
3. Shield footprints SH1–SH4: removed closed **F.CrtYd** rectangles so parts inside cans are not flagged as courtyard-overlapping the can (cans remain locked).
4. Part–part courtyard overlaps cleared by re-spacing (PA cans, SH1/SH2 blocks).
5. SH1: unfiltered switches (U8/U6/U7) on the **left**; filters + coupler (FL1, L11–L13, U3) on the **right** toward J1; **GND via row** on the centre line between them.
6. U1/U2: thermal via array upgraded to **3×3** (9× drill 0.2 mm, filled/capped per fab note); ring of GND vias around each QFN; B.Cu heatsink mask opening enlarged to **12×12 mm**.

### DRC (courtyard gate)

| Check | Result |
|-------|--------|
| `courtyards_overlap` | **0** |
| Other errors (pre-routing) | clearance / silk / unconnected expected until Phase 2; 499 unconnected |
| Report | `kicad-cli pcb drc` after placement fixes |

Updated F.Cu plot: [docs/img/layout/placement_FCu.svg](img/layout/placement_FCu.svg) / [placement_FCu.pdf](img/layout/placement_FCu.pdf).

## Thermal (U1 / U2, 4 W dissipation each)

Sources: GRF5604DS — θjc Stage1 **80 °C/W**, Stage2 **20 °C/W**; Tj,max **190 °C** (MTTF note). User load: **4 W** continuous dissipation per PA.

| Path element | Estimate |
|--------------|----------|
| θjc (Stage2, governs at high Pout) | **20 °C/W** |
| 3×3 filled Cu vias, drill 0.2 mm, h=1.6 mm | ≈ **14 °C/W** (9 in parallel; plated-only ≈28 °C/W) |
| B.Cu pad 12×12 mm → heatsink (TIM) | needs specified TIM / sink (order **1–5 °C/W**) |
| Heatsink to ambient | application-dependent |

**Junction:** \(T_j = T_\mathrm{case} + P\cdot\theta_{jc}\). At 4 W and θjc=20 °C/W, junction is **80 °C above case**.

| Case / sink | Tj at P=4 W | vs 190 °C |
|-------------|-------------|-----------|
| Tcase = 85 °C (hot board, weak sink) | **165 °C** | ~25 °C margin |
| Tcase = 60 °C (adequate sink on 12×12) | **140 °C** | ~50 °C margin |
| Tcase = 110 °C (no useful sink) | **190 °C** | **0 margin — fail** |

**Verdict:** On-board via array + 12×12 B.Cu contact is **necessary but not sufficient** alone. A heatsink (or chassis contact) on the B.Cu opening that holds package-base/case ≲ **70–85 °C** at 4 W is required for comfortable margin. If that cannot be met: more vias (does little once filled 3×3 saturates), larger B.Cu pad, or lower dissipation / duty cycle.

Fab notes (unchanged intent): **ENIG**; **filled/capped** thermal vias; controlled impedance on RF_50 after stackup choice.

### PA NTC sense table (TH1 / TH2 → U9 ADS1118)

Parts: Murata **NCU15XH103F60RC** (10 kΩ @25 °C, B25/50 = **3380 K** ±1%); pull-up **10 kΩ** to **+3V3**; sense node = NTC to GND.  
\(R(T)=R_{25}\exp\!\big[B(1/T-1/T_{25})\big]\) with \(T\) in kelvin (Murata short sheet only tabulates 20–30 °C; B-equation used for −20…+120 °C).  
\(V_\mathrm{sense}=3.3\cdot R/(10\,\mathrm{k}\Omega+R)\).  

**PGA:** ADS1118 **±4.096 V** (PGA[2:0]=001). Single-ended vs GND: code \(=\mathrm{round}(V/4.096\cdot 32768)\). PGA ±2.048 V would clip below ~0 °C (\(V_{-20}\approx 2.91\,\mathrm{V}\)).

| T (°C) | R (Ω) | V_sense (V) | ADS1118 code |
|--------|------:|------------:|-------------:|
| −20 | 75022 | 2.9119 | 23295 |
| −15 | 57926 | 2.8142 | 22513 |
| −10 | 45168 | 2.7018 | 21615 |
| −5 | 35548 | 2.5755 | 20604 |
| 0 | 28224 | 2.4367 | 19493 |
| 5 | 22595 | 2.2876 | 18301 |
| 10 | 18231 | 2.1311 | 17049 |
| 15 | 14821 | 1.9705 | 15764 |
| 20 | 12133 | 1.8090 | 14472 |
| 25 | 10000 | 1.6500 | 13200 |
| 30 | 8295 | 1.4962 | 11970 |
| 35 | 6922 | 1.3499 | 10799 |
| 40 | 5810 | 1.2127 | 9702 |
| 45 | 4903 | 1.0857 | 8686 |
| 50 | 4160 | 0.9695 | 7756 |
| 55 | 3547 | 0.8641 | 6913 |
| 60 | 3039 | 0.7692 | 6153 |
| 65 | 2616 | 0.6842 | 5474 |
| 70 | 2261 | 0.6086 | 4869 |
| 75 | 1963 | 0.5415 | 4332 |
| 80 | 1711 | 0.4821 | 3857 |
| 85 | 1497 | 0.4297 | 3437 |
| 90 | 1315 | 0.3834 | 3067 |
| 95 | 1158 | 0.3426 | 2741 |
| 100 | 1024 | 0.3066 | 2453 |
| 105 | 909 | 0.2749 | 2199 |
| 110 | 809 | 0.2469 | 1975 |
| 115 | 722 | 0.2222 | 1777 |
| 120 | 646 | 0.2003 | 1602 |

**Firmware thresholds** (board temperature near the PA; calibrate vs case temperature on hardware):

| Event | T (°C) | ≈ V_sense | ≈ code (±4.096 V) |
|-------|--------|-----------|-------------------|
| Warning / power reduction | **70** | 0.609 V | 4869 |
| TX stop | **85** | 0.430 V | 3437 |
| Restart allowed below | **60** | 0.769 V | 6153 |

Channels: `PA_TEMP_UHF` → AIN1 (TH1 in SH2); `PA_TEMP_VHF` → AIN2 (TH2 in SH4). Lower voltage / code = hotter.

## Schematic ↔ PCB pre-check

| Check | Result |
|-------|--------|
| Netlist refs vs PCB refs | **159 / 159** match; **0** missing; **0** orphans (incl. PA temp TH1/TH2 + R37–R40, C58–C61) |
| Design C actives present | U1/U2 GRF5604; U5 IN_sel; U6 T/R; U7 band; U8 OUT_comb; U4 GALI-6+; U10/U11 PE4312; U12 Heimdall; U3 coupler; FL1; Y1 |

**Note on reference designators:** the live schematic uses **U5–U8** for the four PE42820s, **U4** for GALI-6+, **U12** for Heimdall (not the U4/U11/U13 numbering in older Design C prose). Placement and this note use the **netlist** refs.

---

## Stackup

Read from Board Setup (`sdr-repeater.kicad_pcb`):

| Layer | Type | Thickness | Notes |
|-------|------|-----------|-------|
| F.Cu | copper | 0.035 mm | RF + components |
| dielectric 1 | prepreg FR4 | **0.1 mm**, εr **4.5**, tanδ 0.02 | RF reference height |
| In1.Cu | copper | 0.035 mm | **solid GND** (RF reference) |
| dielectric 2 | core FR4 | 0.535 mm, εr 4.5 | |
| In2.Cu | copper | 0.035 mm | control / digital |
| dielectric 3 | prepreg FR4 | 0.1 mm, εr 4.5 | |
| In3.Cu | copper | 0.035 mm | power |
| dielectric 4 | core FR4 | 0.535 mm, εr 4.5 | |
| In4.Cu | copper | 0.035 mm | GND |
| dielectric 5 | prepreg FR4 | 0.1 mm, εr 4.5 | |
| B.Cu | copper | 0.035 mm | GND + thermal |
| Board | | **1.6 mm** | |

Copper finish in file was `None` → fab note requests **ENIG**. εr/thickness are present in the board file (not assumed).

**Layer use (target):** F.Cu RF+parts; In1 GND (no cuts under RF except documented pad relief); In2 control; In3 power; In4 GND; B.Cu GND + heatsink (stitched).

---

## Net classes / stackup — option (b) confirmed

Custom rules: `PCB/sdr-repeater/sdr-repeater.kicad_dru`.  
**Fab stackup unchanged.** RF reference under RF_50 runs is **In2** (In1 copper cleared).

### Layer rules (option b)

| Layer | Rule |
|-------|------|
| **In1** | Solid GND everywhere **except** keepout under every RF_50 run. Keepout width = track + both coplanar gaps + 0.25 mm each side = **1.20 + 2×0.6 + 2×0.25 = 2.90 mm**. Keep In1 solid under PA_MATCH and under IC footprints; start In1 cut-out where the vendor layout ends. |
| **In2** | Solid **GND pour inside SH1–SH4 can areas only**. No other nets on In2 inside cans. Control/digital may use In2 **outside** cans only. |
| **In3** | Power + control that must enter a can (between In2 and In4 GND). |
| **In4 / B.Cu** | GND (+ thermal on B.Cu). |

### DC / high-power

| Net / rail | Current | Width | Clearance |
|------------|---------|-------|-----------|
| PA VCC feeds | 2.05 A | ≥ **0.65 mm** | 0.6 mm |

### PA_MATCH

| Rule | Value |
|------|-------|
| Width | **≥ 0.72 mm**, short as possible |
| Clearance | **0.6 mm** |
| 50 Ω | **No** |
| In1 | Remains solid under these nets |

### RF_50 (option b)

| Rule | Value |
|------|-------|
| Reference | F.Cu over **In2** (In1 cleared), εr=4.5, h_eff≈**0.635 mm** |
| Width | **1.20 mm** (calculated W50≈1.20 mm; Z≈50 Ω) |
| Coplanar gap | **0.6 mm** |
| Current floor | ≥ 0.21 mm by 0.3 mm/A @ 0.7 A — **1.20 mm satisfies** |
| Transitions | Taper 1.20 mm → pad width, as short as possible; vendor layouts under PE42820 / PE4312 / LFCN-490+ / RDC / GRF5604 |
| Stitching | Fence vias along In1 cut-out edge: F.Cu coplanar GND ↔ In1 cut edge ↔ In2 ↔ all GND; pitch **≤ 3 mm** |

---

## Placement

### Can assignment

Cans are Würth **36907406S**, **44.37 × 44.37 × 9.75 mm** (locked positions).

**Reassignment (post-`c781f16`):** SH2 ↔ SH3 block swap so both PA outputs can face **SH1** on short shared-wall paths; RFIC/driver leave the top-left can.

| Can | Centre (mm) | Block | Major refs |
|-----|-------------|-------|------------|
| **SH2** | 94.32, 51.92 | UHF PA + match + bias/enable + TH1/C58 | U1, L1–L4, C1–C14, Q1–Q3, TH1, C58 |
| **SH3** | 95.07, 104.68 | RFIC + RX DSA + TX driver + IN_sel | U12, Y1, U10, U11, U4, U5, R24–R36, L14–L16, FB3 |
| **SH4** | 141.20, 104.68 | VHF PA + match (**unchanged** block) | U2, L5–L10, C15–C27, Q4–Q6, TH2, C60 |
| **SH1** | 141.07, 51.92 | Filters + coupler + T/R + band + OUT_comb + SWR (**unchanged**) | U8, U6, U7, FL1, L11–L13, U3, U9, D1/D2 |

**Why:** Keep high-power PAs out of the RFIC/DSA can; put UHF PA in **SH2** so its RF out (+X) faces the shared wall with **SH1**; leave VHF PA in **SH4** (east of SH1 column) with existing match layout. ADS1118 sense passives R37–R40 / C59 / C61 stay near U9 (outside PA cans).

**Orientation:** U1 (UHF) at ~**(98.3, 50.9)**, rot **0°** — RF out toward SH1, shifted east toward the shared wall. U2 (VHF) remains rot **0°** in SH4 (block unchanged). Inductor **90°** pairs preserved. GRF5604 EP **3×3** thermal vias move with each PA footprint; **12×12 / 5×5** `B.Mask` heatsink openings moved with U1 and restored with U2.

**Rules check:** PAs (SH2/SH4) do **not** share a can with RX attenuators/RFIC (SH3). Filters + coupler share **SH1** with the high-power switches (signal-flow order into J1).

| Can | Approx. courtyard occupancy | Can footprint area | Usable (1 mm wall) |
|-----|----------------------------|--------------------|--------------------|
| each | see plots | 44.37² ≈ **1969 mm²** | 42.37² ≈ **1795 mm²** |
| SH1 | densest (~40 parts) | OK with 0402/0603 | tight; verify courtyard DRC after unlock |
| SH2 | ~28 parts (UHF PA) | OK | air-core L3 lid clearance |
| SH3 | ~32 parts (RFIC) | OK | |
| SH4 | ~28 parts (VHF PA) | OK | air-cores L6/L7 lid clearance |

Bus ferrites **FB4–FB9** placed within **≤ 5 mm** of J2/J3 pin areas (outside cans). EEPROM U13 and bulk caps near bus, away from RF cans.

### Signal-flow order

- **TX:** U12 → R30 bypass / U4 driver → U5 IN_sel → U1/U2 → U8 OUT_comb → U6 T/R → U7 band → FL1 / VHF LPF → U3 → J1  
- **RX:** J1 → U3 → filters → U7 → U6 → U10 → U11 → U12  

### Inductor pairs (axes)

| Pair | Types | Handling |
|------|-------|----------|
| L3 (0908SQ / AC2218 air-core, horizontal) & L4 (LQW wirewound, horizontal) | horizontal | **90°** rotation (L4 at 90°) |
| L6 & L7 (WE-CAIR air-core, horizontal) | horizontal | **90°** (L7 at 90°) |
| L9 & L10 (chip inductors) | multilayer (vertical axis) | rotation ineffective → **spacing** + L10 at 90° for courtyard |
| L11 & L12 (VHF filter) | chip / wirewound small | L12 at **90°**; L13 spaced |
| L15 & L16 (RX / driver bias) | chip | L16 at **90°** |
| L1 & L2 (UHF input) | chip | L2 at **90°** + separation |

### GRF5604 cooling

- Footprint `QFN-16-1EP_…_ThermalVias` provides **4×** thru-hole thermal vias on EP, drill **0.2 mm** (~8 mil) — matches DS “multiple 8-mil vias beneath package”.
- Fab note on `Cmts.User`: **ENIG**; **filled/capped** vias under PA EPs; **50 Ω ±10%** controlled impedance on RF.
- `B.Mask` filled 5×5 mm rects under U1/U2 centres mark **heatsink copper exposure** on B.Cu; no components placed on B.Cu under PAs.

### Part height vs can (9.75 mm)

| Part | Typical height | vs 9.75 mm can |
|------|----------------|----------------|
| GRF5604 QFN | ~0.9 mm | OK |
| PE42820 QFN | ~0.9 mm | OK |
| WE-CAIR 4248 (L6/L7) | ~2 mm class | OK; keep off lid |
| 0908SQ / AC2218 (L3) | ~3 mm class air-core | OK; keep away from lid / wall |
| GALI-6+ SOT-89 | ~1.6 mm | OK |

### TCXO Y1

Placed in **SH3** next to U12 with short path (harmonics 5×32=160 MHz, 14×32=448 MHz in-band).

### Footprint audit (ICs / RF)

Audited pad size / orientation / pitch vs land pattern for **U1–U12, FL1, Y1, L1–L16, J1** (PCB instances). Goal: catch “pad rotated onto its pitch” (same class of bug as L3 / U2).

| Part | Result |
|------|--------|
| L3 `0908SQ-23N` | Already fixed earlier: pad **270°** removed; **0.64×2.8** at ±0.95 |
| U1 GRF5604 QFN-16 | Land matches library: LR **0.825×0.25**, TB **0.25×0.825**, no per-pad rotation |
| U2 GRF5604 QFN-16 | Board instance keeps equivalent land (pad `@90` with swapped size); same as prior DRC-clean fix — **not** long-axis-on-pitch at rot 0° |
| U4 GALI-6+ | Replaced KiCad `SOT-89-3` (tab shorted RF pads) with **`SDR-lib:GALI-6+_DF782_PL019`** per Mini-Circuits DF782 / PL-019 (RF pads cleared from GND tab/EP). DNP kept. |
| U3 RDC-20-52 | Pad 5 is **ISOLATE (DO NOT USE)** — not grounded. Footprint: shortened pad 5 / pulled center PTH / trimmed vertical GND pour so NC clears GND copper. |
| U5–U12, FL1, Y1, L1–L2, L4–L16, J1 | No pad-on-pitch defects found |

After can reassignment + zone refill: **`courtyards_overlap` = 0**. Residual **`shorting_items` = 2** are the same footprint-local pairs as on `c781f16` (U3 NC–GND, U4 SOT-89 pad1–pad2), not placement shorts. Unconnected nets expected (routing ripped).

---

## Routing

RF_50 **option (b)** confirmed. Prior Phase 2 copper was **ripped** on can reassignment (all tracks/vias except can-wall and board-edge **GND stitch**; zones kept and refilled). Re-route with gated script `scripts/route_gated_v1.py` (per-net width/via/length/DRC gates).

### Stage 1 — PA_MATCH (done)

| Item | Result |
|------|--------|
| Nets | `Net-(C3-Pad2)`, `Net-(C1-Pad2)`, `Net-(C6-Pad2)`, `Net-(C10-Pad2)`, `Net-(C17-Pad2)`, `Net-(C15-Pad2)` — **6/6 gates passed** |
| Width | **0.72 mm** trunk; ≤2 mm pad tapers; **0 vias** |
| Placement | UHF out match (C6/C7/L3/L4/C10/C13/TH1) nudged for courtyard-clean escape; L4 @270°, C6/C7 @90° (KiCad Y-down pad math) |
| Courtyard | **0** overlaps after placement |
| Note | VHF out match nets `Net-(C20/C24/C26-Pad2)` are not yet in the PA_MATCH netclass list — add + route before treating Stage 1 as board-complete |

### Stage 2 — RF_50_LONG / RF_LOCAL (done)

| Item | Result |
|------|--------|
| Cleanup | Removed **191** orphan In1 keepouts left from the ripped prior Phase 2 (they false-failed RF gates) |
| Pad math | KiCad **Y-down** CCW rotation in `pad_world` (was Y-up; swapped L4 pad1/pad2) |
| QFN entry | LONG trunk **1.20 mm**; LOCAL TX **0.50 mm**; LOCAL RX **0.30 mm**; last **≤2 mm** neck **0.18–0.20 mm** where required |
| Gates passed | **15 / 15** |
| Gates failed / left unrouted | None |
| Gate fixes | KiCad display alias `VHF/UHF-OUT` is matched to sexpr name `VHF{slash}UHF-OUT`; copper rip now removes every segment after KiCad reformat |
| Placement | SH1 switch stack rebuilt: U7 above U6, U8 east, RFC vertical LOCAL corridor, RF2 west corridor and RF1 inter-switch LONG corridor; filter/coupler and bias parts moved off those corridors; SH3 remains U10 → U11 → L16/L15 → U12 |
| Courtyard | **0** overlaps |
| Script | `scripts/route_gated_v1.py --stage 2` |

#### RF route inventory

| RF net | Class | Routed length | Explicit widths | Gate |
|--------|-------|--------------:|-----------------|------|
| `PA_UHF_OUT` | RF_50_LONG | 47.491 mm | 1.20 mm + 0.20 mm tapers | Pass |
| `PA_VHF_OUT` | RF_50_LONG | 104.584 mm | 1.20 mm + 0.20 mm tapers | Pass |
| `PA_UHF_IN` | RF_50_LONG | 78.632 mm | 1.20 mm + 0.20 mm tapers | Pass |
| `PA_VHF_IN` | RF_50_LONG | 26.756 mm | 1.20 mm + 0.20 mm tapers | Pass |
| `RF1` | RF_50_LONG | 11.111 mm | 1.20 mm + 0.20 mm tapers | Pass |
| `RFC` | RF_LOCAL TX | 3.941 mm | 0.50 mm + 0.20 mm tapers | Pass |
| `UHF` | RF_50_LONG | 21.563 mm | 1.20 mm + 0.20 mm tapers | Pass |
| `VHF` | RF_50_LONG | 8.300 mm | 1.20 mm + 0.20 mm tapers | Pass |
| `VHF{slash}UHF-OUT` | RF_50_LONG | 35.658 mm | 1.20 mm + 0.20 mm tapers | Pass |
| `RF-antenna` | RF_50_LONG | 28.073 mm | 1.20 mm + 0.20 mm tapers | Pass |
| `RF2` | RF_50_LONG | 18.396 mm | 1.20 mm + 0.20 mm tapers | Pass |
| `RF_IN` | RF_50_LONG | 93.789 mm | 1.20 mm + 0.20 mm tapers | Pass |
| `/Attunators/att-rf` | RF_LOCAL RX | 3.125 mm | 0.30 mm | Pass |
| `RF_IN_ATT` | RF_LOCAL RX | 1.575 mm | 0.30 mm | Pass |
| `/RFIC/rf` | RF_LOCAL RX | 6.524 mm total; longest run 3.931 mm | 0.30 mm + 0.18 mm U12 neck | Pass |

LOCAL classification is per component-to-component run. `/RFIC/rf` is a branched net: both runs are ≤5 mm although their summed copper length is 6.524 mm. In1 keepouts are generated only for LONG routes.

### Stages 3–6 (partial)

| Stage | Passed | Remaining |
|-------|--------|-----------|
| 3 — power | `+12V_PA`, 33.794 mm at 0.65 mm | `+5V` — **left unrouted**. Blocker: high-power class needs **0.65 mm width + 0.60 mm clearance**. DIN pitch is 2.54 mm (pad 1.65) so a vertical exit from J2.A3 through column A shorts A2 GND; between-pin escape also fails the 1.75 mm c2c budget. Local PA/QFN/0402 fanouts (U1.12, U2.12/13, C5, R14, …) cannot meet 0.60 mm to opposite pads without shorts. In2 spine geometry is otherwise viable once fanout exists. No rule change attempted. |
| 4 — PA_TEMP/control | **11 / 12**: `PA_TEMP_UHF`, `PA_TEMP_VHF`, `TCXO_CLK`, `TR_SW`, `BAND_SEL`, `RF_ATT_CLK`, `RF_ATT_LE1`, `RF_ATT_LE2`, `SPI_CLK`, `SPI_MOSI`, `SPI_MISO` | `RF_ATT_DATA` — **left unrouted**. Blocker: U10.3 / U11.3 sit on 0.5 mm QFN pitch between `RF_IN` (pad 2, RF_50_LONG **0.60 mm** clearance) and existing `RF_ATT_CLK` fanout vias; every tried F.Cu stub either shorts `/Attunators/att-rf` / `Net-(U10-C1)` or violates RF clearance to `RF_IN`. In3 is saturated by the eleven passed control nets; leftovers use In2. Failed net ripped (no stale copper). |
| 5 — fences/stitching | **290** new GND fence vias installed with no shorts; original 98 GND vias retained | Board-wide non-RF stitching remains |
| 6 — refill/final DRC | Zones refilled; **0 shorts**, **0 courtyard overlaps** | Final gate not passed: **574** violations (clearance 187, track_width 95, silk/lib noise, …) and **463** unconnected (dominated by unrouted `+5V` / `RF_ATT_DATA` plus GND island taps). |

**Router notes:** `scripts/route_gated_v1.py` — inner-layer A* (`astar_layer_path`, PTH-only pad obstacles on In2/In3), AABB stub short checks, staggered via fanout, MST with layer-track awareness (no blind straight fallback), rip-on-control-failure, and In2 explicit corridors for Stage-4 leftovers (`BAND_SEL` / SPI / `RF_ATT_LE2`) with mid-gap J2 entry so DIN row laterals do not short neighbour PTHs.

### Phase 2 status (option b) — superseded by routing reset

| Metric | Result |
|--------|--------|
| Copper | Stage 1 PA_MATCH segments present; stitch GND vias retained |
| Zones | Kept; refilled via `kicad-cli pcb drc --refill-zones --save-board` |
| Courtyard DRC | **0** overlaps |
| Shorts | Footprint-local (U3/U4) only; **0** PA_MATCH routing shorts |
| Unconnected | Expected until RF_50 / power / control stages |

### DRC clean-up pass (post-2b3a3fe)

Zones refilled with `kicad-cli pcb drc --refill-zones --save-board` (KiCad 10.0.8).

| Severity / type | Count (latest filled-zone DRC) | Notes |
|-----------------|--------------------------------|-------|
| Errors total | ~1300 | Dominated by RF density rules |
| `clearance` | 499 | RF_50 / PA_MATCH **0.6 mm** vs skinny autoroute |
| `track_width` | 199 | RF_50 min **1.20 mm**, PA_MATCH min **0.72 mm** |
| `solder_mask_bridge` | 199 | Via/pad density |
| `shorting_items` | ~27 | Down from **199**; L3 pad short **cleared** |
| `unconnected_items` | ~4 | Mostly GND island taps / +5V F–In3 |
| Courtyard overlaps | **0** | |

**Footprint fixes (PCB instance; library updated where applicable):**

| Part | Issue | Fix |
|------|-------|-----|
| L3 `parts:0908SQ-23N` (MPN AC2218SQ-23NG / Coilcraft 0908SQ land) | Pads had erroneous **270°** rotation → size 0.64×2.8 aligned with pitch → **pad overlap short** (+5V to match) | Removed pad rotation; land matches Bourns/Coilcraft (**M2=1.9 mm**, pad **0.64×2.8**). Also cleared +5V F.Cu that ran through pad 2 after orientation fix. |
| U2 QFN-16 (GRF5604) | Left/right pads `0.825×0.25@90` put long axis on pitch → pad–pad shorts | Left/right `0.25×0.825@90`; top/bottom `0.825×0.25@90` |
| L6/L7 WE-CAIR 744912156 | Land **centers 5.16 mm**, pad **2.62×1.48** | Matches Würth recommended pattern — OK |
| C6 ATC 100A 0505 | Pads ±0.85, **0.9×1.2** | Between ATC HD and Normal horizontal — OK (no short) |
| 744912122 | Not on this PCB | — |
| ATC 100B / 1111 | Not on this PCB | — |

**Net classes:** local PA match nets `Net-(C1/C3/C6/C10/C15/C17-Pad2)` moved from `RF_50` to **`PA_MATCH`** (0.72 mm / 0.6 mm).

**RF_50 / PA_MATCH F.Cu sections narrower than class width** (contiguous runs): **35** runs; **29** longer than **3 mm** (must be widened or re-routed in GUI — in-place widen shorts against SH pads / neighbours). Longest examples: `PA_UHF_OUT` ~70 mm, `PA_VHF_OUT` ~67 mm, `PA_UHF_IN` ~58 mm, `RF_IN` ~50 mm at **0.0889 mm**. Short neckdowns ≤3 mm: keep as pad tapers.

**Open / residual (GUI preferred):**

| Item | Location / why headless blocked |
|------|----------------------------------|
| RF_50 → 1.20 mm | Dense cans; autoroute used 0.0889 mm; force 1.2 mm overlaps SH wall pads and parallel RF |
| Remaining shorts (~27) | C35 vs vias/GND; U4 SOT-89 pad1–pad2 (~0.11 mm gap); U3 NC–GND; +1V8 In3 vs J2 C5 |
| GND / +5V unconnected | Island taps after stitch-via purge; F–In3 +5V near L3 after clearing pad-2 copper |
| Stitch vias | Many removed to clear shorts; rebuild at ≥1.5 mm from RF_50 centerlines after widen |

**Option (b) copper plan:** In1 GND with RF_50 keepouts; In2 GND inside SH1–SH4 only; In4/B.Cu GND; control/PA_TEMP into cans on In3.

### PA temperature sense lines (Phase 2 plan)

| Item | Plan |
|------|------|
| Nets | `PA_TEMP_UHF` (AIN1), `PA_TEMP_VHF` (AIN2) |
| Inside SH2 / SH4 | Short F.Cu stubs only from TH*/C10n to a can-wall via; no RF_50 / PA_MATCH adjacency |
| Can transit | Drop to **In3** between In2/In4 GND planes; exit at the can wall |
| Outside cans | Keep off RF_50 / PA_MATCH corridors; fan-out to U9 area |
| Filtering | 10 nF already at NTC (inside can); 1 kΩ + 100 nF at ADC (R38/C59, R40/C61) |

### PA temp placement (Part B)

| Ref | Role | Location |
|-----|------|----------|
| TH1, C58 | UHF NTC + 10 nF | F.Cu inside **SH2**, next to U1 GND pour (~101.8–103.8, 47.7) |
| TH2, C60 | VHF NTC + 10 nF | F.Cu inside **SH4**, next to U2 GND pour (~134.7–136.7, 100.5) |
| R37, R38, C59 | UHF 10 k / 1 k / 100 n | Outside PA cans, left of U9 (~112–114, 34.5–36.5) |
| R39, R40, C61 | VHF 10 k / 1 k / 100 n | Outside PA cans, left of U9 (~112–114, 38.5–40.5) |

Not on B.Cu; not in U1/U2 heatsink openings. Courtyard overlaps after placement: **0**.

---

## Recommendations

1. Confirm **RF_50 option (a) or (b)** before routing.  
2. Specify **heatsink / chassis TIM** for the 12×12 mm B.Cu pads under U1/U2 (required for 4 W continuous).  
3. Can-wall **feed-through filtering** for DC/control: not in schematic — add if EMC requires.  
4. **Add SH5** if SH1 remains too dense after routing.  
5. Map silk/assembly **physical can → block** (sheet SH* refs vs locked can positions).  
6. No components on B.Cu under PA heatsink openings.

---

## Plots

Generated with `kicad-cli` after placement:

| File | Content |
|------|---------|
| [docs/img/layout/placement_FCu.svg](img/layout/placement_FCu.svg) | F.Cu + silk + courtyards |
| [docs/img/layout/placement_FCu.pdf](img/layout/placement_FCu.pdf) | F.Cu plot PDF |
| [docs/img/layout/placement_In1.svg](img/layout/placement_In1.svg) | In1.Cu (RF_50 keepouts) |
| [docs/img/layout/placement_In2.svg](img/layout/placement_In2.svg) | In2.Cu (can GND pours) |
| [docs/img/layout/placement_BCu.svg](img/layout/placement_BCu.svg) | B.Cu + mask/fab (mirrored) |
| [docs/img/layout/placement_3d_top.png](img/layout/placement_3d_top.png) | 3D top render |
